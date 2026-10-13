"""Live activity tracking (steps counted + stillness) for the dashboard.

A small, UI-free tracker that consumes accepted
:class:`~app.sensors.parser.RawReading` objects from the live sensor stream:

    feed(reading)  -> update steps / last-movement state
    summary()      -> a snapshot for the UI

Motion thresholds (``app.config.ACTIVITY_TRACKING``), all in m/s^2:

    deviation = |accel_magnitude - gravity_reference|

    - a deviation >= ``movement_threshold`` counts as *moving*,
    - a *step* is counted on a rising edge that crosses ``step_threshold``,
      clamped by ``step_min_interval_seconds`` (a cadence cap),
    - continuous stillness since the last movement is reported; once it
      exceeds ``sedentary_warn_seconds`` the dashboard suggests a walk.

This is approximate engineering for a wellbeing prototype, not validated
biomechanics.  Steps and stillness are only meaningful while the
accelerometer stream is flowing and the device is being worn; missing
accel values are ignored rather than treated as "still".

This module imports no UI toolkit so it can be unit-tested and reused
outside Streamlit.  Callers should hold their own lock around ``feed`` and
``summary`` (the live reader already serialises its state behind one).
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Mapping, Optional

from app.config import ACTIVITY_TRACKING

__all__ = ["ActivitySummary", "ActivityTracker", "format_duration"]


@dataclass(frozen=True)
class ActivitySummary:
    """A point-in-time view of the tracker's state."""

    steps: int
    moving: bool
    last_movement_seconds_ago: Optional[float]
    sedentary_seconds: Optional[float]  # None when unknown (no movement seen yet)
    warn_seconds: float
    samples: int

    @property
    def stationary_breach(self) -> bool:
        """True when the student has been still long enough to suggest a walk."""
        return (
            self.sedentary_seconds is not None
            and self.sedentary_seconds >= self.warn_seconds
        )

    def to_dict(self) -> dict:
        return {
            "steps": self.steps,
            "moving": self.moving,
            "last_movement_seconds_ago": self.last_movement_seconds_ago,
            "sedentary_seconds": self.sedentary_seconds,
            "warn_seconds": self.warn_seconds,
            "samples": self.samples,
            "stationary_breach": self.stationary_breach,
        }


class ActivityTracker:
    """Incremental step counter and stillness tracker."""

    def __init__(self, config: Optional[Mapping] = None) -> None:
        merged = dict(ACTIVITY_TRACKING)
        if config:
            merged.update(config)
        self.gravity_reference = float(merged["gravity_reference"])
        self.movement_threshold = float(merged["movement_threshold"])
        self.step_threshold = float(merged["step_threshold"])
        self.step_min_interval_seconds = float(merged["step_min_interval_seconds"])
        self.moving_window_seconds = float(merged["moving_window_seconds"])
        self.sedentary_warn_seconds = float(merged["sedentary_warn_seconds"])

        self.steps = 0
        self.samples = 0
        self._prev_deviation = 0.0
        self._last_step_at: Optional[float] = None
        self._last_movement_at: Optional[float] = None

    def feed(self, reading, now: Optional[float] = None) -> None:
        """Process one accepted reading (accel magnitude, in m/s^2)."""
        if reading is None:
            return
        magnitude = getattr(reading, "accel_magnitude", None)
        if magnitude is None:
            return
        if now is None:
            now = time.monotonic()

        deviation = abs(float(magnitude) - self.gravity_reference)
        self.samples += 1

        if deviation >= self.movement_threshold:
            self._last_movement_at = now

        # A step is a rising edge (deviation was below, now at/above the
        # peak threshold), clamped to a sane cadence.
        if (
            deviation >= self.step_threshold
            and self._prev_deviation < self.step_threshold
        ):
            if self._last_step_at is None or (
                now - self._last_step_at
            ) >= self.step_min_interval_seconds:
                self.steps += 1
                self._last_step_at = now

        self._prev_deviation = deviation

    def reset(self) -> None:
        """Clear all accumulated state (e.g. on a new reader/source)."""
        self.steps = 0
        self.samples = 0
        self._prev_deviation = 0.0
        self._last_step_at = None
        self._last_movement_at = None

    def summary(self, now: Optional[float] = None) -> ActivitySummary:
        """Return the current activity snapshot."""
        if now is None:
            now = time.monotonic()

        if self._last_movement_at is None:
            last_movement_seconds_ago = None
            sedentary_seconds = None
            moving = False
        else:
            since = max(0.0, now - self._last_movement_at)
            last_movement_seconds_ago = since
            sedentary_seconds = since
            moving = since < self.moving_window_seconds

        return ActivitySummary(
            steps=self.steps,
            moving=moving,
            last_movement_seconds_ago=last_movement_seconds_ago,
            sedentary_seconds=sedentary_seconds,
            warn_seconds=self.sedentary_warn_seconds,
            samples=self.samples,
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