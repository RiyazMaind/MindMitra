"""Study-session timer with once-per-interval break reminders.

Accumulates the duration of the current *study session* from the movement
states produced by :mod:`app.processing.movement`:

    - the timer **accumulates** while the movement state is
      ``LOW_MOVEMENT`` or ``BRIEF_MOVEMENT`` with fresh sensor data -
      brief hand movements, typing, and wrist rotations do **not** reset
      it;
    - the timer **resets to a new interval** only when
      ``SUSTAINED_ACTIVITY`` is confirmed by the classifier's
      consecutive-window rules;
    - the timer **holds** (neither accumulates nor resets) while sensor
      data is missing, stale, or unclassifiable - absent data is never
      proof of sitting or of movement;
    - a break reminder fires **once** when the session first reaches
      ``break_reminder_seconds`` (2 minutes while testing) and is re-armed
      only when a new interval begins after confirmed sustained activity.

Posture honesty: a wrist-worn accelerometer detects *motion*, not body
posture, so this timer is a **study-session timer** - it does not claim
the person is sitting.  ``posture_confirmed`` is therefore always False
and every reminder log line says so (docs/MOVEMENT_SESSION.md).

Standard library only; no blocking calls.  Callers hold their own lock
(the live reader serialises tracker state behind one).
"""

from __future__ import annotations

import logging
from typing import Mapping, Optional

from app.config import MOVEMENT

logger = logging.getLogger(__name__)

__all__ = ["StudySession"]


class StudySession:
    """Continuous session timer that only resets on confirmed activity."""

    def __init__(self, config: Optional[Mapping] = None) -> None:
        merged = dict(MOVEMENT)
        if config:
            merged.update(config)
        self.break_reminder_seconds = float(merged["break_reminder_seconds"])

        self._base = 0.0
        self._since: Optional[float] = None
        self._started = False
        self.reminder_fired = False
        self.reminder_count = 0  # reminders across all intervals (logs/tests)
        self.interval_id = 0  # increments on each confirmed-activity reset

    @property
    def posture_confirmed(self) -> bool:
        """Always False: wrist motion cannot confirm sitting posture."""
        return False

    def seconds(self, now: float) -> Optional[float]:
        """Session seconds so far; None until the first known-tracking tick."""
        if not self._started:
            return None
        total = self._base
        if self._since is not None:
            total += max(0.0, now - self._since)
        return total

    def advance(
        self,
        now: float,
        *,
        tracking: bool,
        credit_until: Optional[float] = None,
    ) -> None:
        """Tick the timer at ``now``.

        Args:
            now: current host monotonic time.
            tracking: True when sensor data is fresh *and* the movement
                state is LOW_MOVEMENT/BRIEF_MOVEMENT (session counts time).
            credit_until: when ``tracking`` is False and the timer is
                mid-accumulation, only wall time up to this timestamp is
                credited - the caller passes the last evidence point so a
                sensor outage is held, not counted.
        """
        if tracking:
            if self._since is None:
                self._since = now
                self._started = True
            if not self.reminder_fired and (self.seconds(now) or 0.0) >= (
                self.break_reminder_seconds
            ):
                self.reminder_fired = True
                self.reminder_count += 1
                logger.info(
                    "Break reminder #%d fired for study-session interval %d "
                    "at %.0f s (interval %.0f s; wrist sensor confirms "
                    "motion only - posture unconfirmed, see "
                    "docs/MOVEMENT_SESSION.md)",
                    self.reminder_count,
                    self.interval_id,
                    self.seconds(now) or 0.0,
                    self.break_reminder_seconds,
                )
        elif self._since is not None:
            until = now if credit_until is None else min(now, credit_until)
            self._base += max(0.0, until - self._since)
            self._since = None

    def new_interval(self, now: float) -> None:
        """Begin a fresh interval after confirmed sustained activity."""
        self._base = 0.0
        self._since = None
        self._started = True  # a known interval at zero, not "unknown"
        self.reminder_fired = False  # re-arm the reminder for the new interval
        self.interval_id += 1
        logger.info(
            "Sustained activity confirmed at t=%.1f; study-session interval "
            "%d started at 0 s (posture unconfirmed)",
            now,
            self.interval_id,
        )

    def reset(self) -> None:
        """Clear everything (e.g. the live source changed)."""
        self._base = 0.0
        self._since = None
        self._started = False
        self.reminder_fired = False
        self.reminder_count = 0
        self.interval_id = 0
