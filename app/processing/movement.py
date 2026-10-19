"""Rolling-window movement classification for the live sensor stream.

Consumes timestamped :class:`~app.sensors.parser.RawReading` objects (the
MPU6050 accelerometer/gyroscope fields) from the existing pipeline and
classifies the recent movement into one of three states, plus ``UNKNOWN``
when the data cannot support a decision:

    LOW_MOVEMENT        little dynamic acceleration over the recent window
    BRIEF_MOVEMENT      motion present, but not yet confirmed as sustained
    SUSTAINED_ACTIVITY  confirmed by ``confirm_windows`` consecutive ACTIVE
                        windows (e.g. standing up / walking around)
    UNKNOWN             insufficient, stale, or missing data - *never*
                        interpreted as sitting or as movement

Algorithm (details and calibration in docs/MOVEMENT_SESSION.md):

    1. Gravity is estimated with a time-constant-based EMA on the accel
       axes (or on the magnitude alone when axes are missing) and removed,
       leaving the dynamic acceleration; the gyro magnitude is used as a
       second, independent evidence channel when gyro data is present.
    2. Samples are buffered in a rolling window (``window_seconds``,
       initially 30 s).  At every ``evaluation_step_seconds`` the window's
       features are computed: mean/peak dynamic magnitude, the fraction of
       "active" samples, and the fraction of active gyro samples.  A window
       is ACTIVE only when BOTH the intensity and the temporal-fraction
       thresholds pass (accelerometer evidence), or the gyro fraction
       passes (rotation evidence) - so neither a constant low-level tremor
       nor a single large spike classifies as activity.
    3. Window levels feed a state machine with consecutive-window
       confirmation (enter SUSTAINED_ACTIVITY) and consecutive-window
       release (leave a state), which provides hysteresis and prevents a
       single acceleration spike from being classified as walking.
    4. A data gap longer than ``stale_after_seconds`` invalidates the
       in-progress evidence: runs reset, state becomes UNKNOWN, and the
       gravity estimate is re-seeded from the first sample after the gap.

The module is UI-free, uses only the standard library, and performs
bounded work per sample (deques trimmed to the window), so it is safe to
call from the live reader thread.  All thresholds come from
``app.config.MOVEMENT`` (overridable per instance) and are provisional
until calibrated on recorded data from the real device.

Movement classification is deliberately kept separate from physiological
arousal/stress inference: these states describe *motion only* and are
never inputs to stress or arousal scoring.  They are, however, aligned
with the existing motion-artifact flags (``app.processing.quality`` /
``app.processing.features``) so PPG/GSR processing can rely on the same
notion of "the person is moving".
"""

from __future__ import annotations

import math
import time
from collections import deque
from dataclasses import dataclass
from enum import Enum
from typing import Deque, Mapping, Optional, Tuple

from app.config import MOVEMENT

__all__ = [
    "MovementState",
    "DataStatus",
    "WindowLevel",
    "WindowFeatures",
    "MovementClassifier",
]


class MovementState(str, Enum):
    """Coarse movement state of the person (motion only, not posture)."""

    LOW_MOVEMENT = "low_movement"
    BRIEF_MOVEMENT = "brief_movement"
    SUSTAINED_ACTIVITY = "sustained_activity"
    UNKNOWN = "unknown"


class DataStatus(str, Enum):
    """Freshness of the sensor stream (independent of movement state)."""

    MISSING = "missing"  # no valid sample yet
    STALE = "stale"  # last valid sample older than stale_after_seconds
    OK = "ok"


class WindowLevel(str, Enum):
    """Classification of a single evaluated window."""

    LOW = "low"
    ACTIVE = "active"
    UNKNOWN = "unknown"  # insufficient data to judge this window


@dataclass(frozen=True)
class WindowFeatures:
    """Movement features of one evaluated window (host monotonic time)."""

    start: float  # window start time (eval_time - window_seconds)
    end: float  # evaluation time
    samples: int  # valid samples in the window
    coverage: float  # samples / (window_seconds * expected_rate_hz)
    dyn_mean: float  # mean dynamic acceleration magnitude (m/s^2)
    dyn_peak: float  # peak dynamic acceleration magnitude (m/s^2)
    active_fraction: float  # share of samples >= sample_active_threshold
    gyro_fraction: Optional[float]  # share of gyro samples active; None = no gyro
    level: WindowLevel

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)

    def to_dict(self) -> dict:
        return {
            "start": self.start,
            "end": self.end,
            "samples": self.samples,
            "coverage": self.coverage,
            "dyn_mean": self.dyn_mean,
            "dyn_peak": self.dyn_peak,
            "active_fraction": self.active_fraction,
            "gyro_fraction": self.gyro_fraction,
            "level": self.level.value,
        }


def _finite(value) -> Optional[float]:
    """Return ``value`` as a finite float, or None when unusable."""
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


class MovementClassifier:
    """Incremental rolling-window movement classifier (thread-safe by caller)."""

    def __init__(self, config: Optional[Mapping] = None) -> None:
        merged = dict(MOVEMENT)
        if config:
            merged.update(config)

        self.gravity_reference = float(merged["gravity_reference"])
        self.gravity_time_constant = float(merged["gravity_time_constant"])
        self.window_seconds = float(merged["window_seconds"])
        self.evaluation_step_seconds = float(merged["evaluation_step_seconds"])
        self.expected_rate_hz = float(merged["expected_rate_hz"])
        self.min_samples = int(merged["min_samples"])
        self.min_coverage = float(merged["min_coverage"])
        self.sample_active_threshold = float(merged["sample_active_threshold"])
        self.intensity_threshold = float(merged["intensity_threshold"])
        self.active_fraction_min = float(merged["active_fraction_min"])
        self.gyro_active_threshold = float(merged["gyro_active_threshold"])
        self.gyro_fraction_min = float(merged["gyro_fraction_min"])
        self.confirm_windows = max(1, int(merged["confirm_windows"]))
        self.release_windows = max(1, int(merged["release_windows"]))
        self.stale_after_seconds = float(merged["stale_after_seconds"])

        # (t, dynamic magnitude, gyro magnitude or None)
        self._samples: Deque[Tuple[float, float, Optional[float]]] = deque()
        self._gravity_vec: Optional[Tuple[float, float, float]] = None
        self._gravity_mag: Optional[float] = None
        self._last_sample_at: Optional[float] = None
        self._last_eval_at: Optional[float] = None
        self._active_run = 0
        self._low_run = 0
        self.state = MovementState.UNKNOWN
        self.last_window: Optional[WindowFeatures] = None
        self.last_active_at: Optional[float] = None  # end of last ACTIVE window
        self.invalid_samples = 0  # rejected: missing/non-finite motion fields

    @property
    def last_sample_at(self) -> Optional[float]:
        """Host time of the most recent accepted sample (None if none yet)."""
        return self._last_sample_at

    # ── ingestion ────────────────────────────────────────────────────

    def feed(self, reading, now: Optional[float] = None) -> bool:
        """Ingest one reading; returns False when its motion data is unusable.

        Missing or non-finite motion values are counted in
        ``invalid_samples`` and *never* treated as stillness or motion.
        """
        if reading is None:
            return False
        if now is None:
            now = time.monotonic()

        ax, ay, az = (
            _finite(getattr(reading, "ax", None)),
            _finite(getattr(reading, "ay", None)),
            _finite(getattr(reading, "az", None)),
        )
        mag = _finite(getattr(reading, "accel_magnitude", None))
        gx, gy, gz = (
            _finite(getattr(reading, "gx", None)),
            _finite(getattr(reading, "gy", None)),
            _finite(getattr(reading, "gz", None)),
        )

        have_axes = ax is not None and ay is not None and az is not None
        if not have_axes and mag is None:
            self.invalid_samples += 1
            return False

        # A data gap invalidates in-progress window evidence: the person
        # may have moved while the stream was down.
        if self._last_sample_at is not None and (
            now - self._last_sample_at
        ) > self.stale_after_seconds:
            self._reset_after_gap(now)

        dyn = self._dynamic(now, (ax, ay, az) if have_axes else None, mag)
        if dyn is None:
            self.invalid_samples += 1
            return False

        gyro: Optional[float] = None
        if gx is not None and gy is not None and gz is not None:
            gyro = math.sqrt(gx * gx + gy * gy + gz * gz)

        self._samples.append((now, dyn, gyro))
        self._last_sample_at = now
        self._maybe_evaluate(now)
        return True

    def summary(self, now: Optional[float] = None) -> dict:
        """Point-in-time snapshot of state, data status, and last window."""
        if now is None:
            now = time.monotonic()
        status = self.data_status(now)
        window = self.last_window
        return {
            "state": self.state,
            "data_status": status,
            "last_window": window,
            "last_active_seconds_ago": (
                None if self.last_active_at is None else max(0.0, now - self.last_active_at)
            ),
            "active_run": self._active_run,
            "low_run": self._low_run,
            "invalid_samples": self.invalid_samples,
        }

    def data_status(self, now: Optional[float] = None) -> DataStatus:
        """Freshness of the stream; independent of the movement state."""
        if now is None:
            now = time.monotonic()
        if self._last_sample_at is None:
            return DataStatus.MISSING
        if (now - self._last_sample_at) > self.stale_after_seconds:
            return DataStatus.STALE
        return DataStatus.OK

    def reset(self) -> None:
        """Clear all state (e.g. the live source changed)."""
        self._samples.clear()
        self._gravity_vec = None
        self._gravity_mag = None
        self._last_sample_at = None
        self._last_eval_at = None
        self._active_run = 0
        self._low_run = 0
        self.state = MovementState.UNKNOWN
        self.last_window = None
        self.last_active_at = None
        self.invalid_samples = 0

    # ── gravity removal ──────────────────────────────────────────────

    def _dynamic(
        self,
        now: float,
        axes: Optional[Tuple[float, float, float]],
        mag: Optional[float],
    ) -> Optional[float]:
        """Update the gravity estimate and return dynamic acceleration (m/s^2)."""
        dt = 0.0
        if self._last_sample_at is not None:
            dt = max(0.0, now - self._last_sample_at)

        if axes is not None:
            ax, ay, az = axes
            if self._gravity_vec is None:
                self._gravity_vec = (ax, ay, az)
            else:
                alpha = self._alpha(dt)
                gx, gy, gz = self._gravity_vec
                self._gravity_vec = (
                    gx + alpha * (ax - gx),
                    gy + alpha * (ay - gy),
                    gz + alpha * (az - gz),
                )
            gx, gy, gz = self._gravity_vec
            dx, dy, dz = ax - gx, ay - gy, az - gz
            return math.sqrt(dx * dx + dy * dy + dz * dz)

        # Magnitude-only fallback (axes missing): same idea, scalar form.
        if mag is None:
            return None
        if self._gravity_mag is None:
            self._gravity_mag = mag
        else:
            alpha = self._alpha(dt)
            self._gravity_mag += alpha * (mag - self._gravity_mag)
        return abs(mag - self._gravity_mag)

    def _alpha(self, dt: float) -> float:
        """EMA coefficient for a gap of ``dt`` seconds (time-constant based)."""
        if self.gravity_time_constant <= 0.0:
            return 1.0
        if dt <= 0.0:
            return 0.0  # no time passed: the estimate cannot move
        return 1.0 - math.exp(-dt / self.gravity_time_constant)

    def _reset_after_gap(self, now: float) -> None:
        """Invalidate evidence and re-seed gravity after a data gap."""
        self._samples.clear()
        self._active_run = 0
        self._low_run = 0
        self.state = MovementState.UNKNOWN
        self.last_window = None
        self._gravity_vec = None
        self._gravity_mag = None
        self._last_eval_at = now  # next window evaluates a full step from now

    # ── window evaluation ────────────────────────────────────────────

    def _maybe_evaluate(self, now: float) -> None:
        if self._last_eval_at is None:
            # First sample only anchors the clock: a one-sample window
            # says nothing, so the first real evaluation happens one
            # evaluation step later with a full window of evidence.
            self._last_eval_at = now
            return
        if (now - self._last_eval_at) < self.evaluation_step_seconds:
            return
        self._evaluate(now)

    def _evaluate(self, now: float) -> None:
        cutoff = now - self.window_seconds
        while self._samples and self._samples[0][0] < cutoff:
            self._samples.popleft()

        n = len(self._samples)
        coverage = n / max(1e-9, self.window_seconds * self.expected_rate_hz)
        level = WindowLevel.UNKNOWN
        dyn_mean = dyn_peak = active_fraction = 0.0
        gyro_fraction: Optional[float] = None

        if n >= self.min_samples and coverage >= self.min_coverage:
            dyns = [s[1] for s in self._samples]
            gyros = [s[2] for s in self._samples if s[2] is not None]
            level, dyn_mean, dyn_peak, active_fraction, gyro_fraction = (
                self._classify(dyns, gyros)
            )

        self.last_window = WindowFeatures(
            start=now - self.window_seconds,
            end=now,
            samples=n,
            coverage=coverage,
            dyn_mean=dyn_mean,
            dyn_peak=dyn_peak,
            active_fraction=active_fraction,
            gyro_fraction=gyro_fraction,
            level=level,
        )
        self._last_eval_at = now
        self._apply_level(level, now)

    def _classify(
        self,
        dyn_values: list,
        gyro_values: list,
    ) -> Tuple[WindowLevel, float, float, float, Optional[float]]:
        """Decide one window from its per-sample features.

        A window is ACTIVE only when the *intensity* AND the temporal
        *fraction* of active samples both pass their thresholds (or the
        gyro fraction passes on its own), so neither a constant
        low-level tremor nor a single large spike reads as activity.
        Boundaries use ``>=`` (a value exactly at the threshold counts).
        Kept as a pure method so threshold boundaries are unit-testable.
        """
        n = len(dyn_values)
        if n == 0:  # caller guarantees min_samples; defensive
            return WindowLevel.UNKNOWN, 0.0, 0.0, 0.0, None
        dyn_mean = sum(dyn_values) / n
        dyn_peak = max(dyn_values)
        active = sum(1 for d in dyn_values if d >= self.sample_active_threshold)
        active_fraction = active / n
        gyro_fraction: Optional[float] = None
        if gyro_values:
            gyro_active = sum(
                1 for g in gyro_values if g >= self.gyro_active_threshold
            )
            gyro_fraction = gyro_active / len(gyro_values)

        accel_active = (
            dyn_mean >= self.intensity_threshold
            and active_fraction >= self.active_fraction_min
        )
        gyro_active_window = (
            gyro_fraction is not None and gyro_fraction >= self.gyro_fraction_min
        )
        level = (
            WindowLevel.ACTIVE
            if (accel_active or gyro_active_window)
            else WindowLevel.LOW
        )
        return level, dyn_mean, dyn_peak, active_fraction, gyro_fraction

    # ── state machine ────────────────────────────────────────────────

    def _apply_level(self, level: WindowLevel, now: float) -> None:
        if level is WindowLevel.UNKNOWN:
            return  # insufficient data: hold state, freeze run counters

        if level is WindowLevel.ACTIVE:
            self._low_run = 0
            self._active_run += 1
            self.last_active_at = now
            if self._active_run >= self.confirm_windows:
                self.state = MovementState.SUSTAINED_ACTIVITY
            elif self.state is not MovementState.SUSTAINED_ACTIVITY:
                self.state = MovementState.BRIEF_MOVEMENT
            return

        # LOW window
        self._active_run = 0
        self._low_run += 1
        if self.state in (
            MovementState.SUSTAINED_ACTIVITY,
            MovementState.BRIEF_MOVEMENT,
        ):
            if self._low_run >= self.release_windows:
                self.state = MovementState.LOW_MOVEMENT
        else:  # LOW_MOVEMENT or UNKNOWN
            self.state = MovementState.LOW_MOVEMENT
