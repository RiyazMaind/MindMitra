"""
MindMitra - Windowed Feature Extraction
=======================================
Modular, pure, testable feature functions for the ESP32 sensor stream.

Scope (Phase 3 of the sensor-data work):
    - windowed heart-rate summaries (from the firmware BPM estimate)
    - GSR baseline and baseline-relative change (raw ADC counts)
    - accelerometer magnitude / variability
    - gyroscope activity (magnitude)
    - a signal-quality summary for the window (reusing Phase 2 flags)

Out of scope on purpose:
    - no stress classification, no ML, no recommendations, no interventions
    - no per-person baseline storage/versioning (that is a later phase)

Design rules (docs/DATA_CONTRACT.md, docs/SENSOR_PROCESSING.md):
    - Raw readings are immutable; functions only *read* them.
    - Sensor availability is separate from signal quality.
    - ``None`` (``available=False``) means a feature could not be computed
      meaningfully; ``0.0`` (``available=True``) is a genuine measured zero.
      The two must never be conflated.
    - Unusable/flagged samples are excluded from a feature, not corrected.
    - Motion values are *provisional* until the chip identity and scale
      factors are confirmed (``motion_sensor_scale_unverified``).
    - Window sizes and thresholds are configurable per call.

Units:
    - BPM      : beats per minute (firmware estimate, unvalidated).
    - GSR      : raw 12-bit ADC counts (NOT microsiemens).
    - Accel    : m/s^2, provisional scaling.
    - Gyro     : rad/s, provisional scaling.
    - Fractions / slopes: dimensionless / ADC counts per second.
"""

from __future__ import annotations

import csv
import math
import os
import statistics
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from app.config import FEATURES
from app.processing.quality import ReadingQuality, assess_readings, default_limits, load_raw_readings
from app.sensors.parser import RawReading


FEATURE_VERSION = "features-v1"

# Feature caveat / status flags.
FLAG_INSUFFICIENT = "insufficient_samples"
FLAG_BPM_UNVALIDATED = "bpm_firmware_estimate_unvalidated"
FLAG_LOW_BEAT_COVERAGE = "low_beat_coverage"
FLAG_MOTION_CONTAMINATION = "movement_contamination"
FLAG_GSR_UNCALIBRATED = "gsr_adc_uncalibrated"
FLAG_GSR_RAIL = "gsr_rail_excluded"
FLAG_NO_BASELINE = "no_baseline"
FLAG_BASELINE_ZERO = "baseline_zero"
FLAG_MOTION_PROVISIONAL = "motion_sensor_scale_unverified"
FLAG_ACCEL_DERIVED = "accel_magnitude_derived"

_UNIT_BPM = "BPM"
_UNIT_ADC = "ADC counts (uncalibrated)"
_UNIT_FRACTION = "fraction"
_UNIT_SLOPE = "ADC counts/s"
_UNIT_ACCEL = "m/s^2 (provisional)"
_UNIT_GYRO = "rad/s (provisional)"
_UNIT_COUNT = "samples"
_UNIT_BOOL = "bool"


# ── Configuration ────────────────────────────────────────────────────


def default_feature_config() -> Dict:
    """Return a fresh copy of the project feature thresholds."""
    return dict(FEATURES)


def _resolve_config(config: Optional[Dict]) -> Dict:
    if not config:
        return default_feature_config()
    merged = default_feature_config()
    merged.update(config)
    return merged


def _resolve_limits(limits: Optional[Dict]) -> Dict:
    # Delegate to the Phase 2 quality defaults so motion thresholds match.
    return default_limits() if not limits else {**default_limits(), **limits}


# ── Small numeric helpers ────────────────────────────────────────────


def _finite(value) -> Optional[float]:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values)


def _stdev(values: Sequence[float]) -> Optional[float]:
    if not values:
        return None
    mean = _mean(values)
    return math.sqrt(sum((v - mean) ** 2 for v in values) / max(len(values) - 1, 1))


def _slope_per_second(times_ms: Sequence[int], values: Sequence[float]) -> Optional[float]:
    """Least-squares slope of value vs time (per second)."""
    n = len(values)
    if n < 2:
        return None
    xs = [(t - times_ms[0]) / 1000.0 for t in times_ms]
    mx = _mean(xs)
    my = _mean(values)
    denom = sum((x - mx) ** 2 for x in xs)
    if denom == 0:
        return 0.0
    return sum((x - mx) * (v - my) for x, v in zip(xs, values)) / denom


# ── Result types ─────────────────────────────────────────────────────


@dataclass(frozen=True)
class FeatureValue:
    """
    One named feature value plus its availability metadata.

    ``value is None`` iff ``available is False``.  A computed value of
    ``0.0`` with ``available True`` is a genuine zero, not a missing value.
    """

    name: str
    value: Optional[float]
    unit: str
    available: bool
    reliable: bool
    provisional: bool = False
    n_used: int = 0
    n_total: int = 0
    flags: Tuple[str, ...] = ()

    def is_zero(self) -> bool:
        """True only for an available feature whose value is exactly 0."""
        return self.available and self.value == 0.0


def _fv(
    name: str,
    value: Optional[float],
    unit: str,
    available: bool,
    reliable: bool = True,
    provisional: bool = False,
    n_used: int = 0,
    n_total: int = 0,
    flags: Sequence[str] = (),
) -> FeatureValue:
    return FeatureValue(
        name=name,
        value=value,
        unit=unit,
        available=available,
        reliable=reliable,
        provisional=provisional,
        n_used=n_used,
        n_total=n_total,
        flags=tuple(flags),
    )


def _unavailable(
    name: str,
    unit: str,
    reason: str,
    n_total: int,
    n_used: int = 0,
    provisional: bool = False,
) -> FeatureValue:
    return _fv(name, None, unit, False, False, provisional, n_used, n_total, (reason,))


def _aggregate_flags(groups: Sequence["FeatureValue"]) -> Tuple[str, ...]:
    seen: List[str] = []
    for fv in groups:
        for flag in fv.flags:
            if flag not in seen:
                seen.append(flag)
    return tuple(seen)


# ── Quality-flag plumbing (respect Phase 2 annotations) ──────────────


def _quality_sequence(
    readings: Sequence[RawReading],
    quality: Optional[Sequence[ReadingQuality]],
    limits: Dict,
) -> Sequence[ReadingQuality]:
    if quality is None:
        return assess_readings(readings, limits=limits).readings
    if len(quality) != len(readings):
        raise ValueError(
            f"quality length {len(quality)} does not match readings {len(readings)}"
        )
    return quality


def _flags_by_index(
    readings: Sequence[RawReading],
    quality: Optional[Sequence[ReadingQuality]],
    limits: Dict,
) -> List[frozenset]:
    resolved = _quality_sequence(readings, quality, limits)
    return [
        frozenset(r.quality_flags) | frozenset(q.flags)
        for r, q in zip(readings, resolved)
    ]


# ── Usable-value predicates ──────────────────────────────────────────


def _bpm_value(reading: RawReading, flags: frozenset) -> Optional[float]:
    value = _finite(reading.bpm)
    if value is None or value <= 0:
        return None
    if {"bpm_unavailable", "missing:bpm", "non_finite:bpm", "bpm_out_of_range"} & flags:
        return None
    return value


def _is_railed(reading: RawReading, flags: frozenset) -> bool:
    return reading.gsr_adc is not None and bool(
        {"gsr_adc_rail_low", "gsr_adc_rail_high"} & flags
    )


def _gsr_value(reading: RawReading, flags: frozenset) -> Optional[float]:
    value = reading.gsr_adc
    if value is None:
        return None
    if {
        "missing:gsr_adc",
        "non_finite:gsr_adc",
        "gsr_adc_out_of_range",
        "gsr_adc_rail_low",
        "gsr_adc_rail_high",
    } & flags:
        return None
    return float(value)


def _accel_magnitude(reading: RawReading, flags: frozenset):
    """Return (magnitude, derived) or (None, derived)."""
    bad = {
        "missing:accel_magnitude",
        "non_finite:accel_magnitude",
        "accel_magnitude_out_of_range",
        "accel_magnitude_inconsistent",
    }
    if "accel_magnitude_inconsistent" not in flags:
        mag = _finite(reading.accel_magnitude)
        if mag is not None and not (bad & flags):
            return mag, False
    axes = [_finite(reading.ax), _finite(reading.ay), _finite(reading.az)]
    if any(a is None for a in axes):
        return None, False
    return math.sqrt(sum(a * a for a in axes)), True


def _gyro_magnitude(reading: RawReading, flags: frozenset) -> Optional[float]:
    gx = _finite(reading.gx)
    gy = _finite(reading.gy)
    gz = _finite(reading.gz)
    if gx is None or gy is None or gz is None:
        return None
    if {
        "missing:gx", "missing:gy", "missing:gz",
        "non_finite:gx", "non_finite:gy", "non_finite:gz",
        "gx_out_of_range", "gy_out_of_range", "gz_out_of_range",
    } & flags:
        return None
    return math.sqrt(gx * gx + gy * gy + gz * gz)


def _window_is_moving(
    readings: Sequence[RawReading], flags_by: Sequence[frozenset], config: Dict
) -> bool:
    mags = [
        m
        for m, _ in (
            _accel_magnitude(r, fl) for r, fl in zip(readings, flags_by)
        )
        if m is not None
    ]
    if len(mags) < 2:
        return False
    std = _stdev(mags)
    return std is not None and std > config["movement_std_threshold"]


# ── Heart rate ───────────────────────────────────────────────────────


@dataclass(frozen=True)
class HeartRateFeatures:
    valid_beat_count: FeatureValue
    valid_beat_fraction: FeatureValue
    median_bpm: FeatureValue
    mean_bpm: FeatureValue
    std_bpm: FeatureValue
    min_bpm: FeatureValue
    max_bpm: FeatureValue

    def _values(self) -> Tuple[FeatureValue, ...]:
        return (
            self.valid_beat_count,
            self.valid_beat_fraction,
            self.median_bpm,
            self.mean_bpm,
            self.std_bpm,
            self.min_bpm,
            self.max_bpm,
        )

    @property
    def flags(self) -> Tuple[str, ...]:
        return _aggregate_flags(self._values())

    def to_dict(self) -> Dict[str, Optional[float]]:
        return {fv.name: fv.value for fv in self._values()}


def compute_heart_rate_features(
    readings: Sequence[RawReading],
    *,
    quality: Optional[Sequence[ReadingQuality]] = None,
    limits: Optional[Dict] = None,
    config: Optional[Dict] = None,
) -> HeartRateFeatures:
    """Windowed heart-rate summaries from valid firmware BPM estimates."""
    cfg = _resolve_config(config)
    lim = _resolve_limits(limits)
    flags_by = _flags_by_index(readings, quality, lim)
    n_total = len(readings)

    values = [
        v
        for v in (_bpm_value(r, fl) for r, fl in zip(readings, flags_by))
        if v is not None
    ]
    n_used = len(values)

    count = _fv("hr_valid_beat_count", float(n_used), _UNIT_COUNT, True, True, False, n_used, n_total)
    fraction = _fv(
        "hr_valid_beat_fraction",
        (n_used / n_total) if n_total else 0.0,
        _UNIT_FRACTION,
        True,
        True,
        False,
        n_used,
        n_total,
    )

    if n_used < cfg["min_samples"]:
        un = lambda name, unit: _unavailable(name, unit, FLAG_INSUFFICIENT, n_total, n_used)
        return HeartRateFeatures(
            count,
            fraction,
            un("hr_median_bpm", _UNIT_BPM),
            un("hr_mean_bpm", _UNIT_BPM),
            un("hr_std_bpm", _UNIT_BPM),
            un("hr_min_bpm", _UNIT_BPM),
            un("hr_max_bpm", _UNIT_BPM),
        )

    flags = [FLAG_BPM_UNVALIDATED]
    reliable = True
    if fraction.value < cfg["min_hr_valid_fraction"]:
        flags.append(FLAG_LOW_BEAT_COVERAGE)
        reliable = False
    if _window_is_moving(readings, flags_by, cfg):
        flags.append(FLAG_MOTION_CONTAMINATION)
        reliable = False
    stat_flags = tuple(flags)

    def stat(name: str, value: float) -> FeatureValue:
        return _fv(name, value, _UNIT_BPM, True, reliable, False, n_used, n_total, stat_flags)

    return HeartRateFeatures(
        count,
        fraction,
        stat("hr_median_bpm", statistics.median(values)),
        stat("hr_mean_bpm", _mean(values)),
        stat("hr_std_bpm", _stdev(values) or 0.0),
        stat("hr_min_bpm", min(values)),
        stat("hr_max_bpm", max(values)),
    )


# ── GSR ──────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class GsrFeatures:
    baseline_adc: FeatureValue
    median_adc: FeatureValue
    mean_adc: FeatureValue
    std_adc: FeatureValue
    min_adc: FeatureValue
    max_adc: FeatureValue
    delta_adc: FeatureValue
    relative_change: FeatureValue
    slope_adc_per_s: FeatureValue
    rail_low_fraction: FeatureValue
    rail_high_fraction: FeatureValue

    def _values(self) -> Tuple[FeatureValue, ...]:
        return (
            self.baseline_adc,
            self.median_adc,
            self.mean_adc,
            self.std_adc,
            self.min_adc,
            self.max_adc,
            self.delta_adc,
            self.relative_change,
            self.slope_adc_per_s,
            self.rail_low_fraction,
            self.rail_high_fraction,
        )

    @property
    def flags(self) -> Tuple[str, ...]:
        return _aggregate_flags(self._values())

    def to_dict(self) -> Dict[str, Optional[float]]:
        return {fv.name: fv.value for fv in self._values()}


def compute_gsr_baseline(
    readings: Sequence[RawReading],
    *,
    quality: Optional[Sequence[ReadingQuality]] = None,
    limits: Optional[Dict] = None,
    config: Optional[Dict] = None,
) -> FeatureValue:
    """Robust (median) GSR ADC baseline from a (quiet) set of readings."""
    cfg = _resolve_config(config)
    lim = _resolve_limits(limits)
    flags_by = _flags_by_index(readings, quality, lim)
    n_total = len(readings)

    values = []
    rail_excluded = False
    for r, fl in zip(readings, flags_by):
        v = _gsr_value(r, fl)
        if v is not None:
            values.append(v)
        elif _is_railed(r, fl):
            rail_excluded = True

    if len(values) < cfg["min_samples"]:
        return _unavailable(
            "gsr_baseline_adc", _UNIT_ADC, FLAG_INSUFFICIENT, n_total, len(values)
        )

    flags = [FLAG_GSR_UNCALIBRATED]
    if rail_excluded:
        flags.append(FLAG_GSR_RAIL)
    return _fv(
        "gsr_baseline_adc",
        statistics.median(values),
        _UNIT_ADC,
        True,
        True,
        False,
        len(values),
        n_total,
        flags,
    )


def compute_gsr_features(
    readings: Sequence[RawReading],
    *,
    baseline_adc: Optional[float] = None,
    quality: Optional[Sequence[ReadingQuality]] = None,
    limits: Optional[Dict] = None,
    config: Optional[Dict] = None,
) -> GsrFeatures:
    """GSR window statistics plus baseline-relative change (raw ADC counts)."""
    cfg = _resolve_config(config)
    lim = _resolve_limits(limits)
    flags_by = _flags_by_index(readings, quality, lim)
    n_total = len(readings)

    pair = [
        (r.time_ms, v)
        for r, v in (
            (r, _gsr_value(r, fl)) for r, fl in zip(readings, flags_by)
        )
        if v is not None
    ]
    values = [v for _, v in pair]
    n_used = len(values)

    rails_low = sum(
        1 for r, fl in zip(readings, flags_by) if _is_railed(r, fl) and "gsr_adc_rail_low" in fl
    )
    rails_high = sum(
        1 for r, fl in zip(readings, flags_by) if _is_railed(r, fl) and "gsr_adc_rail_high" in fl
    )
    rail_low_fraction = _fv(
        "gsr_rail_low_fraction",
        (rails_low / n_total) if n_total else 0.0,
        _UNIT_FRACTION,
        True,
        True,
        False,
        n_used,
        n_total,
    )
    rail_high_fraction = _fv(
        "gsr_rail_high_fraction",
        (rails_high / n_total) if n_total else 0.0,
        _UNIT_FRACTION,
        True,
        True,
        False,
        n_used,
        n_total,
    )

    if baseline_adc is None:
        baseline_fv = _unavailable("gsr_baseline_adc", _UNIT_ADC, FLAG_NO_BASELINE, n_total, n_used)
    else:
        baseline_fv = _fv("gsr_baseline_adc", float(baseline_adc), _UNIT_ADC, True, True, False, 0, n_total)

    if n_used < cfg["min_samples"]:
        un = lambda name, unit: _unavailable(name, unit, FLAG_INSUFFICIENT, n_total, n_used)
        return GsrFeatures(
            baseline_fv,
            un("gsr_median_adc", _UNIT_ADC),
            un("gsr_mean_adc", _UNIT_ADC),
            un("gsr_std_adc", _UNIT_ADC),
            un("gsr_min_adc", _UNIT_ADC),
            un("gsr_max_adc", _UNIT_ADC),
            un("gsr_delta_adc", _UNIT_ADC),
            un("gsr_relative_change", _UNIT_FRACTION),
            un("gsr_slope_adc_per_s", _UNIT_SLOPE),
            rail_low_fraction,
            rail_high_fraction,
        )

    rail_fraction = rail_low_fraction.value + rail_high_fraction.value
    reliable = rail_fraction <= cfg["max_rail_fraction"]
    if _window_is_moving(readings, flags_by, cfg):
        reliable = False

    flags = [FLAG_GSR_UNCALIBRATED]
    if (rails_low + rails_high) > 0:
        flags.append(FLAG_GSR_RAIL)
    if _window_is_moving(readings, flags_by, cfg):
        flags.append(FLAG_MOTION_CONTAMINATION)
    stat_flags = tuple(flags)

    median = statistics.median(values)

    def stat(name: str, value: float, unit: str = _UNIT_ADC) -> FeatureValue:
        return _fv(name, value, unit, True, reliable, False, n_used, n_total, stat_flags)

    if baseline_adc is None:
        delta_fv = _unavailable("gsr_delta_adc", _UNIT_ADC, FLAG_NO_BASELINE, n_total, n_used)
        relative_fv = _unavailable("gsr_relative_change", _UNIT_FRACTION, FLAG_NO_BASELINE, n_total, n_used)
    else:
        delta = median - float(baseline_adc)
        delta_fv = stat("gsr_delta_adc", delta)
        if baseline_adc > 0:
            relative_fv = stat("gsr_relative_change", delta / float(baseline_adc), _UNIT_FRACTION)
        else:
            relative_fv = _unavailable(
                "gsr_relative_change", _UNIT_FRACTION, FLAG_BASELINE_ZERO, n_total, n_used
            )

    times = [t for t, _ in pair]
    slope = _slope_per_second(times, values)
    if slope is None:
        slope_fv = _unavailable("gsr_slope_adc_per_s", _UNIT_SLOPE, FLAG_INSUFFICIENT, n_total, n_used)
    else:
        slope_fv = stat("gsr_slope_adc_per_s", slope, _UNIT_SLOPE)

    return GsrFeatures(
        baseline_fv,
        stat("gsr_median_adc", median),
        stat("gsr_mean_adc", _mean(values)),
        stat("gsr_std_adc", _stdev(values) or 0.0),
        stat("gsr_min_adc", min(values)),
        stat("gsr_max_adc", max(values)),
        delta_fv,
        relative_fv,
        slope_fv,
        rail_low_fraction,
        rail_high_fraction,
    )


# ── Accelerometer ────────────────────────────────────────────────────


@dataclass(frozen=True)
class AccelFeatures:
    magnitude_mean: FeatureValue
    magnitude_std: FeatureValue
    magnitude_min: FeatureValue
    magnitude_max: FeatureValue
    movement_detected: FeatureValue

    def _values(self) -> Tuple[FeatureValue, ...]:
        return (
            self.magnitude_mean,
            self.magnitude_std,
            self.magnitude_min,
            self.magnitude_max,
            self.movement_detected,
        )

    @property
    def flags(self) -> Tuple[str, ...]:
        return _aggregate_flags(self._values())

    def to_dict(self) -> Dict[str, Optional[float]]:
        return {fv.name: fv.value for fv in self._values()}


def compute_accel_features(
    readings: Sequence[RawReading],
    *,
    quality: Optional[Sequence[ReadingQuality]] = None,
    limits: Optional[Dict] = None,
    config: Optional[Dict] = None,
) -> AccelFeatures:
    """Accelerometer magnitude statistics and a movement flag."""
    cfg = _resolve_config(config)
    lim = _resolve_limits(limits)
    flags_by = _flags_by_index(readings, quality, lim)
    n_total = len(readings)

    mags = []
    derived = False
    for r, fl in zip(readings, flags_by):
        mag, was_derived = _accel_magnitude(r, fl)
        if mag is not None:
            mags.append(mag)
            derived = derived or was_derived

    if len(mags) < cfg["min_samples"]:
        un = lambda name, unit: _unavailable(name, unit, FLAG_INSUFFICIENT, n_total, len(mags), True)
        return AccelFeatures(
            un("accel_magnitude_mean", _UNIT_ACCEL),
            un("accel_magnitude_std", _UNIT_ACCEL),
            un("accel_magnitude_min", _UNIT_ACCEL),
            un("accel_magnitude_max", _UNIT_ACCEL),
            un("accel_movement_detected", _UNIT_BOOL),
        )

    flags = [FLAG_MOTION_PROVISIONAL]
    if derived:
        flags.append(FLAG_ACCEL_DERIVED)
    std = _stdev(mags)
    moving = std is not None and std > cfg["movement_std_threshold"]

    def stat(name: str, value: float) -> FeatureValue:
        return _fv(name, value, _UNIT_ACCEL, True, True, True, len(mags), n_total, tuple(flags))

    movement_flags = tuple(flags + (["movement_high"] if moving else []))
    return AccelFeatures(
        stat("accel_magnitude_mean", _mean(mags)),
        stat("accel_magnitude_std", std if std is not None else 0.0),
        stat("accel_magnitude_min", min(mags)),
        stat("accel_magnitude_max", max(mags)),
        _fv(
            "accel_movement_detected",
            1.0 if moving else 0.0,
            _UNIT_BOOL,
            True,
            True,
            True,
            len(mags),
            n_total,
            movement_flags,
        ),
    )


# ── Gyroscope ────────────────────────────────────────────────────────


@dataclass(frozen=True)
class GyroFeatures:
    magnitude_mean: FeatureValue
    magnitude_std: FeatureValue
    magnitude_max: FeatureValue

    def _values(self) -> Tuple[FeatureValue, ...]:
        return (self.magnitude_mean, self.magnitude_std, self.magnitude_max)

    @property
    def flags(self) -> Tuple[str, ...]:
        return _aggregate_flags(self._values())

    def to_dict(self) -> Dict[str, Optional[float]]:
        return {fv.name: fv.value for fv in self._values()}


def compute_gyro_features(
    readings: Sequence[RawReading],
    *,
    quality: Optional[Sequence[ReadingQuality]] = None,
    limits: Optional[Dict] = None,
    config: Optional[Dict] = None,
) -> GyroFeatures:
    """Gyroscope magnitude statistics (provisional units)."""
    cfg = _resolve_config(config)
    lim = _resolve_limits(limits)
    flags_by = _flags_by_index(readings, quality, lim)
    n_total = len(readings)

    mags = [
        m
        for m in (_gyro_magnitude(r, fl) for r, fl in zip(readings, flags_by))
        if m is not None
    ]

    if len(mags) < cfg["min_samples"]:
        un = lambda name: _unavailable(name, _UNIT_GYRO, FLAG_INSUFFICIENT, n_total, len(mags), True)
        return GyroFeatures(
            un("gyro_magnitude_mean"),
            un("gyro_magnitude_std"),
            un("gyro_magnitude_max"),
        )

    flags = (FLAG_MOTION_PROVISIONAL,)

    def stat(name: str, value: float) -> FeatureValue:
        return _fv(name, value, _UNIT_GYRO, True, True, True, len(mags), n_total, flags)

    std = _stdev(mags)
    return GyroFeatures(
        stat("gyro_magnitude_mean", _mean(mags)),
        stat("gyro_magnitude_std", std if std is not None else 0.0),
        stat("gyro_magnitude_max", max(mags)),
    )


# ── Window quality summary ───────────────────────────────────────────


@dataclass(frozen=True)
class WindowQualitySummary:
    n_total: int
    missing_fraction: FeatureValue
    bpm_availability: FeatureValue
    gsr_availability: FeatureValue
    accel_availability: FeatureValue
    gyro_availability: FeatureValue
    stale_count: int
    time_reset_count: int
    movement_contaminated: bool
    flags: Tuple[str, ...] = ()

    def to_dict(self) -> Dict[str, Optional[float]]:
        return {
            "missing_fraction": self.missing_fraction.value,
            "bpm_availability": self.bpm_availability.value,
            "gsr_availability": self.gsr_availability.value,
            "accel_availability": self.accel_availability.value,
            "gyro_availability": self.gyro_availability.value,
            "stale_count": self.stale_count,
            "time_reset_count": self.time_reset_count,
            "movement_contaminated": 1 if self.movement_contaminated else 0,
        }


def summarize_window_quality(
    readings: Sequence[RawReading],
    *,
    quality: Optional[Sequence[ReadingQuality]] = None,
    limits: Optional[Dict] = None,
    config: Optional[Dict] = None,
) -> WindowQualitySummary:
    """Aggregate availability/signal-quality facts for one window."""
    cfg = _resolve_config(config)
    lim = _resolve_limits(limits)
    flags_by = _flags_by_index(readings, quality, lim)
    n_total = len(readings)

    missing = stale = reset = 0
    bpm_avail = gsr_avail = accel_avail = gyro_avail = 0
    for r, fl in zip(readings, flags_by):
        if any(f.startswith("missing:") for f in fl):
            missing += 1
        if "stale_data" in fl:
            stale += 1
        if "time_ms_reset" in fl:
            reset += 1
        if r.bpm is not None:
            bpm_avail += 1
        if r.gsr_adc is not None:
            gsr_avail += 1
        if r.accel_magnitude is not None or None not in (r.ax, r.ay, r.az):
            accel_avail += 1
        if None not in (r.gx, r.gy, r.gz):
            gyro_avail += 1

    if n_total == 0:
        missing_fv = _unavailable("missing_fraction", _UNIT_FRACTION, FLAG_INSUFFICIENT, 0)

        def avail(name, count):
            return _unavailable(name, _UNIT_FRACTION, FLAG_INSUFFICIENT, 0)
    else:
        missing_fv = _fv(
            "missing_fraction", missing / n_total, _UNIT_FRACTION, True, True, False,
            n_total - missing, n_total,
        )

        def avail(name, count):
            return _fv(name, count / n_total, _UNIT_FRACTION, True, True, False, count, n_total)

    bpm_fv = missing_fv if n_total == 0 else avail("bpm_availability", bpm_avail)
    gsr_fv = missing_fv if n_total == 0 else avail("gsr_availability", gsr_avail)
    accel_fv = missing_fv if n_total == 0 else avail("accel_availability", accel_avail)
    gyro_fv = missing_fv if n_total == 0 else avail("gyro_availability", gyro_avail)

    movement = _window_is_moving(readings, flags_by, cfg)
    flags = (FLAG_MOTION_CONTAMINATION,) if movement else ()

    return WindowQualitySummary(
        n_total=n_total,
        missing_fraction=missing_fv,
        bpm_availability=bpm_fv,
        gsr_availability=gsr_fv,
        accel_availability=accel_fv,
        gyro_availability=gyro_fv,
        stale_count=stale,
        time_reset_count=reset,
        movement_contaminated=movement,
        flags=flags,
    )


# ── Window orchestration ─────────────────────────────────────────────


@dataclass(frozen=True)
class WindowMeta:
    window_index: int
    session_id: str
    start_time_ms: int
    end_time_ms: int
    n_total: int


@dataclass(frozen=True)
class WindowFeatures:
    meta: WindowMeta
    heart_rate: HeartRateFeatures
    gsr: GsrFeatures
    accel: AccelFeatures
    gyro: GyroFeatures
    quality: WindowQualitySummary
    version: str = FEATURE_VERSION

    @property
    def flags(self) -> Tuple[str, ...]:
        merged: List[str] = []
        for group in (
            self.heart_rate.flags,
            self.gsr.flags,
            self.accel.flags,
            self.gyro.flags,
            self.quality.flags,
        ):
            for flag in group:
                if flag not in merged:
                    merged.append(flag)
        return tuple(merged)

    def to_dict(self) -> Dict[str, object]:
        data: Dict[str, object] = {
            "window_index": self.meta.window_index,
            "session_id": self.meta.session_id,
            "start_time_ms": self.meta.start_time_ms,
            "end_time_ms": self.meta.end_time_ms,
            "n_total": self.meta.n_total,
        }
        data.update(self.heart_rate.to_dict())
        data.update(self.gsr.to_dict())
        data.update(self.accel.to_dict())
        data.update(self.gyro.to_dict())
        data.update(self.quality.to_dict())
        data["flags"] = "|".join(self.flags)
        data["feature_version"] = self.version
        return data


def compute_window_features(
    readings: Sequence[RawReading],
    *,
    window_index: int = 0,
    baseline_adc: Optional[float] = None,
    quality: Optional[Sequence[ReadingQuality]] = None,
    limits: Optional[Dict] = None,
    config: Optional[Dict] = None,
) -> WindowFeatures:
    """Compute every feature group for a single window of readings."""
    cfg = _resolve_config(config)
    lim = _resolve_limits(limits)
    resolved_quality = _quality_sequence(readings, quality, lim)

    session_id = readings[0].session_id if readings else ""
    start = readings[0].time_ms if readings else 0
    end = readings[-1].time_ms if readings else 0
    meta = WindowMeta(window_index, session_id, start, end, len(readings))

    return WindowFeatures(
        meta=meta,
        heart_rate=compute_heart_rate_features(readings, quality=resolved_quality, limits=lim, config=cfg),
        gsr=compute_gsr_features(readings, baseline_adc=baseline_adc, quality=resolved_quality, limits=lim, config=cfg),
        accel=compute_accel_features(readings, quality=resolved_quality, limits=lim, config=cfg),
        gyro=compute_gyro_features(readings, quality=resolved_quality, limits=lim, config=cfg),
        quality=summarize_window_quality(readings, quality=resolved_quality, limits=lim, config=cfg),
        version=cfg["version"],
    )


def compute_windows(
    readings: Sequence[RawReading],
    *,
    window_size: Optional[int] = None,
    baseline_readings: Optional[Sequence[RawReading]] = None,
    limits: Optional[Dict] = None,
    config: Optional[Dict] = None,
) -> List[WindowFeatures]:
    """
    Split readings into contiguous, non-overlapping windows and extract
    features for each.  ``window_size`` overrides the config default.

    When ``baseline_readings`` is given, a single GSR baseline is derived
    from it and applied to every window.
    """
    cfg = _resolve_config(config)
    lim = _resolve_limits(limits)
    size = window_size or cfg["window_size"]
    if size < 1:
        raise ValueError("window_size must be >= 1")

    baseline_adc: Optional[float] = None
    if baseline_readings:
        baseline = compute_gsr_baseline(baseline_readings, limits=lim, config=cfg)
        baseline_adc = baseline.value if baseline.available else None

    windows: List[WindowFeatures] = []
    for index, start in enumerate(range(0, len(readings), size)):
        chunk = readings[start : start + size]
        windows.append(
            compute_window_features(
                chunk,
                window_index=index,
                baseline_adc=baseline_adc,
                limits=lim,
                config=cfg,
            )
        )
    return windows


# ── CSV report + CLI support ─────────────────────────────────────────


WINDOW_FEATURE_COLUMNS = [
    "window_index",
    "session_id",
    "start_time_ms",
    "end_time_ms",
    "n_total",
    "hr_valid_beat_count",
    "hr_valid_beat_fraction",
    "hr_median_bpm",
    "hr_mean_bpm",
    "hr_std_bpm",
    "hr_min_bpm",
    "hr_max_bpm",
    "gsr_baseline_adc",
    "gsr_median_adc",
    "gsr_mean_adc",
    "gsr_std_adc",
    "gsr_min_adc",
    "gsr_max_adc",
    "gsr_delta_adc",
    "gsr_relative_change",
    "gsr_slope_adc_per_s",
    "gsr_rail_low_fraction",
    "gsr_rail_high_fraction",
    "accel_magnitude_mean",
    "accel_magnitude_std",
    "accel_magnitude_min",
    "accel_magnitude_max",
    "accel_movement_detected",
    "gyro_magnitude_mean",
    "gyro_magnitude_std",
    "gyro_magnitude_max",
    "missing_fraction",
    "bpm_availability",
    "gsr_availability",
    "accel_availability",
    "gyro_availability",
    "stale_count",
    "time_reset_count",
    "movement_contaminated",
    "flags",
    "feature_version",
]


def _cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "1" if value else "0"
    return str(value)


def write_features_csv(windows: Sequence[WindowFeatures], output_path: str) -> None:
    """Write a per-window feature report CSV (raw input is left untouched)."""
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(WINDOW_FEATURE_COLUMNS)
        for window in windows:
            data = window.to_dict()
            writer.writerow([_cell(data.get(column)) for column in WINDOW_FEATURE_COLUMNS])


def run_features_on_csv(
    input_path: str,
    output_path: str,
    *,
    window_size: Optional[int] = None,
    limits: Optional[Dict] = None,
    config: Optional[Dict] = None,
) -> List[WindowFeatures]:
    """Extract window features from a stored raw session CSV and write a report."""
    readings = load_raw_readings(input_path)
    windows = compute_windows(readings, window_size=window_size, limits=limits, config=config)
    write_features_csv(windows, output_path)
    return windows
