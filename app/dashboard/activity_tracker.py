"""Live activity tracking (steps + movement state + study session).

A small, UI-free tracker that consumes accepted
:class:`~app.sensors.parser.RawReading` objects from the live sensor stream:

    feed(reading)  -> update steps, movement classification, session timer
    summary()      -> a snapshot for the UI

It composes three pieces:

    - a debounced **step counter** (rising edge over the accelerometer
      magnitude, config ``ACTIVITY_TRACKING``) - unchanged behaviour;
    - :class:`app.processing.movement.MovementClassifier`, which turns
      the accelerometer/gyroscope stream into rolling-window movement
      states (``LOW_MOVEMENT`` / ``BRIEF_MOVEMENT`` /
      ``SUSTAINED_ACTIVITY`` / ``UNKNOWN``, config ``MOVEMENT``);
    - :class:`app.dashboard.study_session.StudySession`, the sitting
      timer: it counts time while the person stays in the same place,
      ignores small sitting movements, resets to 0 when a walking bout
      starts, holds while sensor data is missing/stale, and fires one
      break reminder per interval (2 minutes while testing).

Motion classification describes *motion only*.  Sitting posture cannot be
confirmed from a wrist sensor, so ``sedentary_seconds`` is a
**study-session** duration (``posture_confirmed`` is always False), and
movement is never used as evidence of physiological arousal or stress
(docs/MOVEMENT_SESSION.md).  Missing accel values are ignored rather
than treated as "still".

This module imports no UI toolkit so it can be unit-tested and reused
outside Streamlit.  Callers should hold their own lock around ``feed``
and ``summary`` (the live reader already serialises its state behind one).
"""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass
from typing import Mapping, Optional

from app.config import ACTIVITY_TRACKING, MOVEMENT
from app.dashboard.study_session import StudySession
from app.processing.movement import (
    DataStatus,
    MovementClassifier,
    MovementState,
    WindowFeatures,
)

__all__ = ["ActivitySummary", "ActivityTracker", "format_duration"]

_STEP_RATE_WINDOW_SECONDS = 60.0


@dataclass(frozen=True)
class ActivitySummary:
    """A point-in-time view of the tracker's state."""

    steps: int
    steps_last_minute: int
    moving: bool
    last_movement_seconds_ago: Optional[float]
    sedentary_seconds: Optional[float]  # study-session seconds; None when unknown
    warn_seconds: float
    samples: int
    movement_state: MovementState
    data_status: DataStatus
    window: Optional[WindowFeatures]  # last evaluated movement window
    reminder_fired: bool
    interval_id: int
    posture_confirmed: bool  # always False: wrist motion != posture

    @property
    def stationary_breach(self) -> bool:
        """True once the break reminder has fired for this interval.

        Fires at most once per sitting interval; re-armed when confirmed
        sustained activity starts a new interval.
        """
        return self.reminder_fired

    def to_dict(self) -> dict:
        return {
            "steps": self.steps,
            "steps_last_minute": self.steps_last_minute,
            "moving": self.moving,
            "last_movement_seconds_ago": self.last_movement_seconds_ago,
            "sedentary_seconds": self.sedentary_seconds,
            "warn_seconds": self.warn_seconds,
            "samples": self.samples,
            "stationary_breach": self.stationary_breach,
            "movement_state": self.movement_state.value,
            "data_status": self.data_status.value,
            "window": None if self.window is None else self.window.to_dict(),
            "reminder_fired": self.reminder_fired,
            "interval_id": self.interval_id,
            "posture_confirmed": self.posture_confirmed,
        }


class ActivityTracker:
    """Incremental step counter, movement classifier, and session timer."""

    def __init__(self, config: Optional[Mapping] = None) -> None:
        merged = dict(ACTIVITY_TRACKING)
        merged.update(MOVEMENT)
        if config:
            merged.update(config)
        # Step-counter parameters (ACTIVITY_TRACKING)
        self.gravity_reference = float(merged["gravity_reference"])
        self.movement_threshold = float(merged["movement_threshold"])
        self.step_threshold = float(merged["step_threshold"])
        self.step_min_interval_seconds = float(merged["step_min_interval_seconds"])
        self.movement_min_duration_seconds = float(
            merged["movement_min_duration_seconds"]
        )
        self.movement_gap_seconds = float(merged["movement_gap_seconds"])
        self.walk_steps_to_start = int(merged.get("walk_steps_to_start", 4))
        self.walk_step_window_seconds = float(
            merged.get("walk_step_window_seconds", 5.0)
        )
        self.walk_hold_seconds = float(merged.get("walk_hold_seconds", 2.5))

        self.classifier = MovementClassifier(config=merged)
        self.session = StudySession(config=merged)

        self.steps = 0
        self.samples = 0
        self._step_times: deque = deque(maxlen=4000)
        self._prev_deviation = 0.0
        self._last_step_at: Optional[float] = None
        self._walking = False
        # Step-gate debounce state (minor/short hand movement is ignored)
        self._motion_started_at: Optional[float] = None
        self._motion_last_at: Optional[float] = None
        self._motion_established = False

    def feed(self, reading, now: Optional[float] = None) -> None:
        """Process one accepted reading (accel/gyro, SI units)."""
        if reading is None:
            return
        magnitude = getattr(reading, "accel_magnitude", None)
        has_axes = any(
            getattr(reading, axis, None) is not None for axis in ("ax", "ay", "az")
        )
        if magnitude is None and not has_axes:
            return  # no motion data at all: ignored, never treated as still
        if now is None:
            now = time.monotonic()

        # Evidence point *before* the new sample: if the stream was silent,
        # the session must hold from here, not count the outage.
        evidence_at = self.classifier.last_sample_at
        self.classifier.feed(reading, now=now)
        self.samples += 1

        if magnitude is not None:
            self._count_step(float(magnitude), now)

        self._advance_session(now, evidence_at)

    def _count_step(self, magnitude: float, now: float) -> None:
        """Debounced rising-edge step counting over the accel magnitude."""
        deviation = abs(magnitude - self.gravity_reference)

        # Debounce: motion only counts once a streak of it has persisted
        # for movement_min_duration_seconds, so minor/short hand movement
        # while sitting is ignored.  Dips shorter than movement_gap_seconds
        # (e.g. between steps) do not break an ongoing streak.
        if deviation >= self.movement_threshold:
            if (
                self._motion_started_at is None
                or (now - self._motion_last_at) > self.movement_gap_seconds
            ):
                self._motion_started_at = now
                self._motion_established = False
            self._motion_last_at = now
            if (
                not self._motion_established
                and (now - self._motion_started_at)
                >= self.movement_min_duration_seconds
            ):
                self._motion_established = True
        elif (
            self._motion_started_at is not None
            and (now - self._motion_last_at) > self.movement_gap_seconds
        ):
            self._motion_started_at = None
            self._motion_established = False

        # A step is a rising edge (deviation was below, now at/above the
        # peak threshold), clamped to a sane cadence, and only while
        # sustained motion has been established.
        if (
            self._motion_established
            and deviation >= self.step_threshold
            and self._prev_deviation < self.step_threshold
        ):
            if self._last_step_at is None or (
                now - self._last_step_at
            ) >= self.step_min_interval_seconds:
                self.steps += 1
                self._last_step_at = now
                self._step_times.append(now)

        self._prev_deviation = deviation

    def _recent_step_count(self, now: float) -> int:
        start = now - self.walk_step_window_seconds
        return sum(1 for stamped in self._step_times if start <= stamped <= now)

    def _update_walking(self, now: float) -> None:
        """Start a walking bout from a short run of steps; ignore isolated steps."""
        if self._recent_step_count(now) >= self.walk_steps_to_start:
            if not self._walking:
                self.session.new_interval(now)
            self._walking = True
            return
        if (
            self._walking
            and self._last_step_at is not None
            and (now - self._last_step_at) > self.walk_hold_seconds
        ):
            self._walking = False

    def _advance_session(self, now: float, evidence_at: Optional[float]) -> None:
        """Tick the sitting timer from live data and walking bouts.

        Small sitting movements do not reset the timer. A walking bout
        does: the clock goes to 0 and stays there until walking stops.
        Missing or stale data holds the last sitting time.
        """
        self._update_walking(now)
        status = self.classifier.data_status(now)
        tracking = status is DataStatus.OK and not self._walking
        credit_until = None if tracking else evidence_at
        self.session.advance(now, tracking=tracking, credit_until=credit_until)

    def reset(self) -> None:
        """Clear all accumulated state (e.g. on a new reader/source)."""
        self.steps = 0
        self.samples = 0
        self._step_times.clear()
        self._prev_deviation = 0.0
        self._last_step_at = None
        self._walking = False
        self._motion_started_at = None
        self._motion_last_at = None
        self._motion_established = False
        self.classifier.reset()
        self.session.reset()

    def summary(self, now: Optional[float] = None) -> ActivitySummary:
        """Return the current activity snapshot."""
        if now is None:
            now = time.monotonic()

        self._advance_session(now, self.classifier.last_sample_at)

        status = self.classifier.data_status(now)
        state = (
            self.classifier.state
            if status is DataStatus.OK
            else MovementState.UNKNOWN
        )
        session_seconds = self.session.seconds(now)
        last_active_at = self.classifier.last_active_at

        window_start = now - _STEP_RATE_WINDOW_SECONDS
        steps_last_minute = sum(
            1 for stamped in self._step_times if window_start <= stamped <= now
        )

        return ActivitySummary(
            steps=self.steps,
            steps_last_minute=steps_last_minute,
            moving=state in (
                MovementState.BRIEF_MOVEMENT,
                MovementState.SUSTAINED_ACTIVITY,
            ),
            last_movement_seconds_ago=(
                None
                if last_active_at is None
                else max(0.0, now - last_active_at)
            ),
            sedentary_seconds=session_seconds,  # study session, posture unconfirmed
            warn_seconds=self.session.break_reminder_seconds,
            samples=self.samples,
            movement_state=state,
            data_status=status,
            window=self.classifier.last_window,
            reminder_fired=self.session.reminder_fired,
            interval_id=self.session.interval_id,
            posture_confirmed=self.session.posture_confirmed,
        )


def format_duration(seconds: Optional[float]) -> str:
    """Render seconds as a compact duration string, e.g. ``25s``, ``4m 03s``."""
    if seconds is None:
        return "-"
    total = max(0, int(round(float(seconds))))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}h {minutes}m"
    if minutes:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"
