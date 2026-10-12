"""
MindMitra - Sensor Data Quality & Validation
=============================================
Modular, per-reading and window-level quality checks for the ESP32 stream.

Scope (Phase 2 of the sensor-data work):
    - missing / invalid readings
    - non-finite values
    - implausible ranges (including ADC rails)
    - stale data (device ``time_ms`` gaps and resets)
    - motion-sensor quality (stationary gravity sanity, movement, gyro bias)

Out of scope on purpose:
    - no physiological interpretation (no stress/arousal claims)
    - no feature extraction or recommendations
    - no baseline establishment

Design rules:
    - Raw readings are immutable; checks only *annotate*.
    - Sensor availability (missing/non-finite) is separate from signal
      quality (ranges, motion).
    - A reading with an issue is flagged, never dropped or corrected here.
    - Thresholds come from ``QUALITY`` in config and can be overridden per
      call (used heavily by tests).

Thresholds are documented in docs/DATA_QUALITY.md.
"""

from __future__ import annotations

import csv
import math
import os
from dataclasses import dataclass
from datetime import datetime
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from app.config import QUALITY
from app.sensors.contract import FIELDS
from app.sensors.parser import RawReading


def default_limits() -> Dict:
    """Return a fresh copy of the project quality thresholds."""
    return dict(QUALITY)


def _resolve_limits(limits: Optional[Dict]) -> Dict:
    """Merge caller overrides onto the project defaults (partial allowed)."""
    if not limits:
        return default_limits()
    merged = default_limits()
    merged.update(limits)
    return merged


def _finite_or_none(value) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, str):
        value = value.strip()
        if value == "":
            return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values)


def _stdev(values: Sequence[float]) -> float:
    mean = _mean(values)
    return math.sqrt(sum((v - mean) ** 2 for v in values) / max(len(values) - 1, 1))


# ── Result types ─────────────────────────────────────────────────────


@dataclass(frozen=True)
class CheckOutcome:
    """Result of a single named quality check."""

    name: str
    passed: bool
    flags: Tuple[str, ...] = ()
    detail: Optional[str] = None


@dataclass(frozen=True)
class ReadingQuality:
    """Quality annotations for one reading."""

    session_id: str
    received_at_utc: datetime
    time_ms: int
    checks: Tuple[CheckOutcome, ...]

    @property
    def passed(self) -> bool:
        return all(c.passed for c in self.checks)

    @property
    def flags(self) -> Tuple[str, ...]:
        out = []
        for c in self.checks:
            out.extend(c.flags)
        return tuple(out)


@dataclass(frozen=True)
class MotionQuality:
    """Quality annotations for one window of motion samples."""

    start_time_ms: int
    end_time_ms: int
    checks: Tuple[CheckOutcome, ...]

    @property
    def passed(self) -> bool:
        return all(c.passed for c in self.checks)

    @property
    def flags(self) -> Tuple[str, ...]:
        out = []
        for c in self.checks:
            out.extend(c.flags)
        return tuple(out)


@dataclass(frozen=True)
class StreamQuality:
    """Full quality assessment of a sequence of readings."""

    readings: Tuple[ReadingQuality, ...]
    motion_windows: Tuple[MotionQuality, ...]


# ── Individual checks ────────────────────────────────────────────────

# Every check returns a CheckOutcome.  The `flags` tuple contains the
# *problem* flags only (flags it is a concern to see).  A check passes
# when there are no problem flags.


def check_non_finite(reading: RawReading, limits: Optional[Dict] = None) -> CheckOutcome:
    """Flag any numeric field that is NaN or infinite."""
    flags = []
    for name in FIELDS:
        value = getattr(reading, name)
        if isinstance(value, (int, float)) and not math.isfinite(value):
            flags.append(f"non_finite:{name}")
    return CheckOutcome(
        name="non_finite", passed=not flags, flags=tuple(flags)
    )


def check_missing(reading: RawReading, limits: Optional[Dict] = None) -> CheckOutcome:
    """Flag required numeric fields that are absent (None)."""
    flags = []
    for name in FIELDS:
        if getattr(reading, name) is None:
            flags.append(f"missing:{name}")
    return CheckOutcome(name="missing", passed=not flags, flags=tuple(flags))


def check_ranges(reading: RawReading, limits: Optional[Dict] = None) -> CheckOutcome:
    """Flag values outside plausibility limits."""
    lim = _resolve_limits(limits)
    flags = []

    bpm = _finite_or_none(reading.bpm)
    if bpm is not None and bpm > 0 and not (lim["bpm_min"] <= bpm <= lim["bpm_max"]):
        flags.append("bpm_out_of_range")

    ir = reading.ir
    if ir is not None and not (lim["ir_min"] <= ir <= lim["ir_max"]):
        flags.append("ir_out_of_range")

    gsr_adc = reading.gsr_adc
    if gsr_adc is not None and not (
        lim["gsr_adc_min"] <= gsr_adc <= lim["gsr_adc_max"]
    ):
        flags.append("gsr_adc_out_of_range")

    axis_max = lim["accel_axis_max"]
    for name in ("ax", "ay", "az"):
        value = _finite_or_none(getattr(reading, name))
        if value is not None and abs(value) > axis_max:
            flags.append(f"{name}_out_of_range")

    gyro_max = lim["gyro_axis_max"]
    for name in ("gx", "gy", "gz"):
        value = _finite_or_none(getattr(reading, name))
        if value is not None and abs(value) > gyro_max:
            flags.append(f"{name}_out_of_range")

    mag = _finite_or_none(reading.accel_magnitude)
    if mag is not None and not (0 <= mag <= lim["accel_magnitude_max"]):
        flags.append("accel_magnitude_out_of_range")

    return CheckOutcome(name="ranges", passed=not flags, flags=tuple(flags))


def check_gsr_rails(reading: RawReading, limits: Optional[Dict] = None) -> CheckOutcome:
    """Flag GSR ADC values saturating near a rail (bad contact / saturation)."""
    lim = _resolve_limits(limits)
    gsr_adc = reading.gsr_adc
    flags = []
    if gsr_adc is not None:
        margin = lim["gsr_rail_margin"]
        if gsr_adc <= lim["gsr_adc_min"] + margin:
            flags.append("gsr_adc_rail_low")
        if gsr_adc >= lim["gsr_adc_max"] - margin:
            flags.append("gsr_adc_rail_high")
    return CheckOutcome(name="gsr_rails", passed=not flags, flags=tuple(flags))


def check_accel_magnitude_consistency(
    reading: RawReading, limits: Optional[Dict] = None
) -> CheckOutcome:
    """
    Verify that accel_magnitude matches the vector magnitude of (ax, ay, az).

    Passes when the data is insufficient to compute either side.
    """
    lim = _resolve_limits(limits)
    axes = [_finite_or_none(reading.ax), _finite_or_none(reading.ay),
            _finite_or_none(reading.az)]
    mag = _finite_or_none(reading.accel_magnitude)
    if any(a is None for a in axes) or mag is None:
        return CheckOutcome(name="accel_magnitude_consistency", passed=True)
    computed = math.sqrt(sum(a * a for a in axes))
    if abs(mag - computed) > lim["accel_magnitude_tolerance"]:
        return CheckOutcome(
            name="accel_magnitude_consistency",
            passed=False,
            flags=("accel_magnitude_inconsistent",),
            detail=f"stored={mag:.3f} vs derived={computed:.3f}",
        )
    return CheckOutcome(name="accel_magnitude_consistency", passed=True)


def check_beat_validity(reading: RawReading, limits: Optional[Dict] = None) -> CheckOutcome:
    """Flag when the firmware reported no usable beat (bpm is None or 0)."""
    if reading.bpm is None or (
        isinstance(reading.bpm, (int, float)) and reading.bpm <= 0
    ):
        return CheckOutcome(
            name="beat_validity",
            passed=False,
            flags=("bpm_unavailable",),
            detail="firmware reported no valid beat (bpm <= 0 or missing)",
        )
    return CheckOutcome(name="beat_validity", passed=True)


def check_staleness(
    previous: Optional[RawReading],
    current: RawReading,
    limits: Optional[Dict] = None,
) -> CheckOutcome:
    """
    Compare device time_ms between consecutive readings.

    Flags ``time_ms_reset`` when the counter goes backwards (device reboot)
    and ``stale_data`` when the gap is implausibly large.
    """
    if previous is None:
        return CheckOutcome(
            name="staleness", passed=True, detail="no previous reading"
        )
    lim = _resolve_limits(limits)
    gap = current.time_ms - previous.time_ms
    if gap < 0:
        return CheckOutcome(
            name="staleness",
            passed=False,
            flags=("time_ms_reset",),
            detail=f"previous={previous.time_ms}, current={current.time_ms}",
        )
    if gap > lim["stale_gap_ms"]:
        return CheckOutcome(
            name="staleness",
            passed=False,
            flags=("stale_data",),
            detail=f"gap_ms={gap}",
        )
    return CheckOutcome(name="staleness", passed=True, detail=f"gap_ms={gap}")


# ── Motion window check ──────────────────────────────────────────────


def check_motion_window(
    readings: Sequence[RawReading], limits: Optional[Dict] = None
) -> CheckOutcome:
    """
    Assess one window of motion samples.

    Flags:
        insufficient_motion_samples: too few usable accel magnitudes.
        movement_high: accel-magnitude variability suggests movement.
        gravity_sanity_failed: while relatively still, the mean accel
            magnitude deviates from expected gravity (~9.81 m/s^2).
        gyro_bias_suspected: while relatively still, mean gyro magnitude
            is unexpectedly large.
    """
    lim = _resolve_limits(limits)
    mags = [
        m for m in (_finite_or_none(r.accel_magnitude) for r in readings) if m is not None
    ]
    if len(mags) < lim["min_motion_samples"]:
        return CheckOutcome(
            name="motion_window",
            passed=False,
            flags=("insufficient_motion_samples",),
            detail=f"usable_samples={len(mags)}",
        )

    mean_mag = _mean(mags)
    std_mag = _stdev(mags)
    flags = []
    still = std_mag <= lim["movement_std_threshold"]
    detail = f"n={len(mags)} mean_mag={mean_mag:.3f} std_mag={std_mag:.3f}"

    if not still:
        flags.append("movement_high")
    else:
        if not (lim["gravity_min"] <= mean_mag <= lim["gravity_max"]):
            flags.append("gravity_sanity_failed")

    gyro_mags = [
        math.sqrt(gx * gx + gy * gy + gz * gz)
        for r in readings
        for (gx, gy, gz) in (
            (
                _finite_or_none(r.gx) or 0.0,
                _finite_or_none(r.gy) or 0.0,
                _finite_or_none(r.gz) or 0.0,
            ),
        )
        if gx is not None and gy is not None and gz is not None
    ]
    if still and gyro_mags:
        mean_gyro = _mean(gyro_mags)
        detail += f" mean_gyro={mean_gyro:.3f}"
        if mean_gyro > lim["gyro_still_bias_max"]:
            flags.append("gyro_bias_suspected")

    return CheckOutcome(
        name="motion_window", passed=not flags, flags=tuple(flags), detail=detail
    )


# ── Orchestration ────────────────────────────────────────────────────


def assess_reading(
    reading: RawReading,
    *,
    previous: Optional[RawReading] = None,
    limits: Optional[Dict] = None,
) -> ReadingQuality:
    """
    Run all per-reading quality checks for one reading.

    Never mutates the reading; returns an immutable ReadingQuality.
    """
    lim = _resolve_limits(limits)
    checks = (
        check_non_finite(reading, limits=lim),
        check_missing(reading, limits=lim),
        check_beat_validity(reading, limits=lim),
        check_ranges(reading, limits=lim),
        check_gsr_rails(reading, limits=lim),
        check_accel_magnitude_consistency(reading, limits=lim),
        check_staleness(previous, reading, limits=lim),
    )
    return ReadingQuality(
        session_id=reading.session_id,
        received_at_utc=reading.received_at_utc,
        time_ms=reading.time_ms,
        checks=checks,
    )


def _windows(readings: Sequence[RawReading], size: int) -> Iterable[List[RawReading]]:
    for i in range(0, len(readings), size):
        yield readings[i : i + size]


def assess_motion_window(
    readings: Sequence[RawReading], limits: Optional[Dict] = None
) -> MotionQuality:
    """Assess one window and return a MotionQuality (window metadata)."""
    lim = _resolve_limits(limits)
    if readings:
        start = readings[0].time_ms
        end = readings[-1].time_ms
    else:
        start = 0
        end = 0
    return MotionQuality(
        start_time_ms=start,
        end_time_ms=end,
        checks=(check_motion_window(readings, limits=lim),),
    )


def assess_readings(
    readings: Sequence[RawReading],
    *,
    window_size: Optional[int] = None,
    limits: Optional[Dict] = None,
) -> StreamQuality:
    """
    Assess a full sequence of readings.

    Per-reading checks include staleness against the previous reading.
    Motion windows are contiguous chunks of ``window_size`` samples
    (default: the configured ``motion_window_size``).
    """
    lim = _resolve_limits(limits)
    per_reading = []
    previous: Optional[RawReading] = None
    for reading in readings:
        per_reading.append(assess_reading(reading, previous=previous, limits=lim))
        previous = reading

    size = window_size or lim["motion_window_size"]
    motion = tuple(
        assess_motion_window(chunk, limits=lim)
        for chunk in _windows(list(readings), size)
    )
    return StreamQuality(readings=tuple(per_reading), motion_windows=motion)


# ── Raw CSV round-trip (read persisted raw data, validated elsewhere) ─


def load_raw_readings(csv_path: str) -> List[RawReading]:
    """
    Rebuild RawReading objects from a raw session CSV written by
    ``app.sensors.storage.RawCsvStore``.  Raw values are read as-stored.
    """
    readings: List[RawReading] = []
    with open(csv_path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            readings.append(
                RawReading(
                    time_ms=int(row["time_ms"]),
                    ir=int(row["ir"]),
                    bpm=_finite_or_none(row["bpm"]),
                    gsr_adc=int(row["gsr_adc"]) if row["gsr_adc"] != "" else None,
                    ax=_finite_or_none(row["ax"]),
                    ay=_finite_or_none(row["ay"]),
                    az=_finite_or_none(row["az"]),
                    gx=_finite_or_none(row["gx"]),
                    gy=_finite_or_none(row["gy"]),
                    gz=_finite_or_none(row["gz"]),
                    accel_magnitude=_finite_or_none(row["accel_magnitude"]),
                    received_at_utc=datetime.fromisoformat(row["received_at_utc"]),
                    session_id=row["session_id"],
                    firmware_version=(row.get("firmware_version") or None),
                    device=(row.get("device") or None),
                    contract_version=row["contract_version"],
                    quality_flags=tuple(
                        f for f in (row.get("quality_flags") or "").split("|") if f
                    ),
                    raw_line=row.get("raw_line", ""),
                )
            )
    return readings


# ── CSV report + CLI ─────────────────────────────────────────────────

QUALITY_CSV_COLUMNS = [
    "session_id",
    "received_at_utc",
    "time_ms",
    "passed",
    "flags",
    "failing_checks",
]


def _failing_check_names(q: ReadingQuality) -> str:
    return "|".join(c.name for c in q.checks if not c.passed)


def write_quality_csv(
    quality: StreamQuality, output_path: str
) -> None:
    """Write a per-reading quality report CSV (raw input is left untouched)."""
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(QUALITY_CSV_COLUMNS)
        for q in quality.readings:
            writer.writerow(
                [
                    q.session_id,
                    q.received_at_utc.isoformat(),
                    q.time_ms,
                    "1" if q.passed else "0",
                    "|".join(q.flags),
                    _failing_check_names(q),
                ]
            )


def run_quality_on_csv(input_path: str, output_path: str) -> StreamQuality:
    """Assess a stored raw session CSV and write a quality report CSV."""
    readings = load_raw_readings(input_path)
    quality = assess_readings(readings)
    write_quality_csv(quality, output_path)
    return quality