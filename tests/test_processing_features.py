"""
Unit tests for the Phase 3 windowed feature extraction.

These tests use synthetic readings only and assert on the *public*
feature API in ``app.processing.features``.  They deliberately cover the
"unavailable vs genuine zero" distinction, quality-flag respect, and
configurable window sizes.
"""

from __future__ import annotations

import math
import os
import tempfile
from datetime import datetime, timezone
from typing import Optional, Sequence

import pytest

from app.processing.features import (
    FEATURE_VERSION,
    AccelFeatures,
    FeatureValue,
    GyroFeatures,
    HeartRateFeatures,
    WindowFeatures,
    WindowQualitySummary,
    compute_accel_features,
    compute_gsr_baseline,
    compute_gsr_features,
    compute_gyro_features,
    compute_heart_rate_features,
    compute_window_features,
    compute_windows,
    default_feature_config,
    run_features_on_csv,
    summarize_window_quality,
    write_features_csv,
)
from app.sensors.parser import RawReading


# ── helpers ──────────────────────────────────────────────────────────

_EPOCH = datetime(2026, 1, 1, tzinfo=timezone.utc)


def make_reading(
    time_ms: int,
    *,
    bpm: Optional[float] = 72.0,
    gsr_adc: Optional[int] = 500,
    ax: Optional[float] = 0.0,
    ay: Optional[float] = 0.0,
    az: Optional[float] = 9.81,
    gx: Optional[float] = 0.0,
    gy: Optional[float] = 0.0,
    gz: Optional[float] = 0.0,
    accel_magnitude: Optional[float] = None,
    quality_flags: Sequence[str] = (),
    session_id: str = "sess-features",
) -> RawReading:
    """Build a RawReading with sensible defaults; derive accel magnitude."""
    if accel_magnitude is None and None not in (ax, ay, az):
        accel_magnitude = math.sqrt(ax * ax + ay * ay + az * az)
    return RawReading(
        time_ms=time_ms,
        ir=118000,
        bpm=bpm,
        gsr_adc=gsr_adc,
        ax=ax,
        ay=ay,
        az=az,
        gx=gx,
        gy=gy,
        gz=gz,
        accel_magnitude=accel_magnitude,
        received_at_utc=_EPOCH,
        session_id=session_id,
        quality_flags=tuple(quality_flags),
    )


def series(count: int, **kwargs) -> list:
    """Build a series of readings, 20 ms apart, time starting at 1000."""
    return [make_reading(1000 + i * 20, **kwargs) for i in range(count)]


# ── config ───────────────────────────────────────────────────────────


def test_default_feature_config_has_window_and_min_samples():
    cfg = default_feature_config()
    assert cfg["window_size"] >= 1
    assert cfg["min_samples"] >= 1
    assert 0.0 < cfg["min_hr_valid_fraction"] <= 1.0


def test_feature_version_is_stable_string():
    assert isinstance(FEATURE_VERSION, str) and FEATURE_VERSION


# ── heart rate ───────────────────────────────────────────────────────


def test_hr_constant_values():
    readings = series(5, bpm=80.0)
    hr = compute_heart_rate_features(readings)
    assert hr.valid_beat_count.value == 5.0
    assert hr.valid_beat_fraction.value == 1.0
    assert hr.median_bpm.value == 80.0
    assert hr.mean_bpm.value == 80.0
    assert hr.min_bpm.value == 80.0
    assert hr.max_bpm.value == 80.0


def test_hr_constant_zero_std_is_genuine_zero_not_unavailable():
    hr = compute_heart_rate_features(series(5, bpm=80.0))
    assert hr.std_bpm.available is True
    assert hr.std_bpm.value == 0.0


def test_hr_known_variability():
    readings = [make_reading(1000 + i * 20, bpm=v) for i, v in enumerate([70.0, 80.0, 90.0])]
    hr = compute_heart_rate_features(readings)
    assert hr.mean_bpm.value == pytest.approx(80.0)
    assert hr.median_bpm.value == pytest.approx(80.0)
    assert hr.std_bpm.value == pytest.approx(10.0)
    assert hr.min_bpm.value == pytest.approx(70.0)
    assert hr.max_bpm.value == pytest.approx(90.0)


def test_hr_zero_and_none_bpm_are_excluded_not_zero():
    readings = [
        make_reading(1000, bpm=80.0),
        make_reading(1020, bpm=0.0),
        make_reading(1040, bpm=None),
        make_reading(1060, bpm=82.0),
        make_reading(1080, bpm=84.0),
    ]
    hr = compute_heart_rate_features(readings)
    assert hr.valid_beat_count.value == 3.0
    assert hr.valid_beat_fraction.value == pytest.approx(0.6)
    assert hr.median_bpm.value == pytest.approx(82.0)


def test_hr_all_invalid_stats_unavailable_count_is_zero():
    readings = series(4, bpm=0.0)
    hr = compute_heart_rate_features(readings)
    assert hr.valid_beat_count.available is True
    assert hr.valid_beat_count.value == 0.0
    assert hr.valid_beat_fraction.value == 0.0
    for fv in (hr.median_bpm, hr.mean_bpm, hr.std_bpm, hr.min_bpm, hr.max_bpm):
        assert fv.available is False
        assert fv.value is None


def test_hr_insufficient_valid_beats_unavailable_with_reason():
    readings = [make_reading(1000, bpm=80.0), make_reading(1020, bpm=81.0)]
    hr = compute_heart_rate_features(readings)
    assert hr.median_bpm.available is False
    assert "insufficient_samples" in hr.median_bpm.flags


def test_hr_out_of_range_bpm_excluded():
    readings = [make_reading(1000, bpm=500.0) for _ in range(3)]
    readings.append(make_reading(1060, bpm=None))
    hr = compute_heart_rate_features(readings)
    assert hr.valid_beat_count.value == 0.0


def test_hr_low_coverage_marks_unreliable():
    readings = [make_reading(1000 + i * 20, bpm=80.0 if i < 3 else 0.0) for i in range(8)]
    hr = compute_heart_rate_features(readings)
    assert hr.median_bpm.available is True
    assert hr.median_bpm.reliable is False
    assert "low_beat_coverage" in hr.median_bpm.flags


def test_hr_features_carry_bpm_unvalidated_flag():
    hr = compute_heart_rate_features(series(5, bpm=80.0))
    assert "bpm_firmware_estimate_unvalidated" in hr.median_bpm.flags


def test_hr_movement_marks_unreliable():
    readings = []
    for i in range(6):
        az = 13.0 if i % 2 == 0 else 6.0
        readings.append(make_reading(1000 + i * 20, bpm=80.0, ax=0.0, ay=0.0, az=az))
    hr = compute_heart_rate_features(readings)
    assert hr.median_bpm.reliable is False
    assert "movement_contamination" in hr.median_bpm.flags


def test_hr_to_dict_uses_prefixed_keys():
    hr = compute_heart_rate_features(series(5, bpm=80.0))
    d = hr.to_dict()
    assert d["hr_median_bpm"] == 80.0
    assert d["hr_valid_beat_count"] == 5.0
    assert "hr_std_bpm" in d


def test_hr_flags_aggregate():
    hr = compute_heart_rate_features(series(5, bpm=80.0))
    assert "bpm_firmware_estimate_unvalidated" in hr.flags


# ── GSR baseline + features ──────────────────────────────────────────


def test_gsr_baseline_is_median_of_usable_values():
    readings = [make_reading(1000 + i * 20, gsr_adc=v) for i, v in enumerate([500, 510, 520])]
    baseline = compute_gsr_baseline(readings)
    assert baseline.available is True
    assert baseline.value == pytest.approx(510.0)


def test_gsr_baseline_excludes_rail_values():
    readings = [make_reading(1000 + i * 20, gsr_adc=v) for i, v in enumerate([500, 510, 520, 5])]
    baseline = compute_gsr_baseline(readings)
    assert baseline.value == pytest.approx(510.0)
    assert "gsr_rail_excluded" in baseline.flags


def test_gsr_baseline_insufficient_when_too_few():
    readings = [make_reading(1000, gsr_adc=500), make_reading(1020, gsr_adc=510)]
    baseline = compute_gsr_baseline(readings)
    assert baseline.available is False
    assert baseline.value is None


def test_gsr_stats_and_delta_relative_change():
    readings = [make_reading(1000 + i * 20, gsr_adc=v) for i, v in enumerate([600, 600, 600])]
    gsr = compute_gsr_features(readings, baseline_adc=500.0)
    assert gsr.baseline_adc.value == pytest.approx(500.0)
    assert gsr.median_adc.value == pytest.approx(600.0)
    assert gsr.mean_adc.value == pytest.approx(600.0)
    assert gsr.std_adc.value == pytest.approx(0.0)
    assert gsr.min_adc.value == pytest.approx(600.0)
    assert gsr.max_adc.value == pytest.approx(600.0)
    assert gsr.delta_adc.value == pytest.approx(100.0)
    assert gsr.relative_change.value == pytest.approx(0.2)


def test_gsr_relative_change_zero_when_equal_to_baseline_is_available_zero():
    readings = [make_reading(1000 + i * 20, gsr_adc=500) for i in range(3)]
    gsr = compute_gsr_features(readings, baseline_adc=500.0)
    assert gsr.delta_adc.available is True
    assert gsr.delta_adc.value == 0.0
    assert gsr.relative_change.available is True
    assert gsr.relative_change.value == 0.0


def test_gsr_no_baseline_makes_delta_and_relative_unavailable():
    readings = [make_reading(1000 + i * 20, gsr_adc=500) for i in range(3)]
    gsr = compute_gsr_features(readings)
    assert gsr.delta_adc.available is False
    assert gsr.delta_adc.value is None
    assert "no_baseline" in gsr.delta_adc.flags
    assert gsr.relative_change.available is False
    assert "no_baseline" in gsr.relative_change.flags


def test_gsr_zero_baseline_makes_relative_unavailable_but_delta_available():
    readings = [make_reading(1000 + i * 20, gsr_adc=100) for i in range(3)]
    gsr = compute_gsr_features(readings, baseline_adc=0.0)
    assert gsr.delta_adc.available is True
    assert gsr.delta_adc.value == pytest.approx(100.0)
    assert gsr.relative_change.available is False
    assert gsr.relative_change.value is None
    assert "baseline_zero" in gsr.relative_change.flags


def test_gsr_slope_positive_for_increasing_series():
    readings = [make_reading(1000 + i * 1000, gsr_adc=v) for i, v in enumerate([500, 510, 520])]
    gsr = compute_gsr_features(readings)
    assert gsr.slope_adc_per_s.value == pytest.approx(10.0)


def test_gsr_rails_excluded_and_fractions_reported():
    readings = [
        make_reading(1000, gsr_adc=5),
        make_reading(1020, gsr_adc=500),
        make_reading(1040, gsr_adc=500),
        make_reading(1060, gsr_adc=500),
        make_reading(1080, gsr_adc=4090),
    ]
    gsr = compute_gsr_features(readings)
    assert gsr.median_adc.value == pytest.approx(500.0)
    assert gsr.rail_low_fraction.value == pytest.approx(0.2)
    assert gsr.rail_high_fraction.value == pytest.approx(0.2)
    assert "gsr_rail_excluded" in gsr.median_adc.flags


def test_gsr_high_rail_fraction_marks_unreliable():
    readings = [make_reading(1000 + i * 20, gsr_adc=4090) for i in range(3)]
    readings += [make_reading(1100 + i * 20, gsr_adc=500) for i in range(3)]
    gsr = compute_gsr_features(readings)
    assert gsr.median_adc.available is True
    assert gsr.median_adc.reliable is False
    assert "gsr_rail_excluded" in gsr.median_adc.flags


def test_gsr_insufficient_samples_unavailable():
    readings = [make_reading(1000, gsr_adc=500), make_reading(1020, gsr_adc=510)]
    gsr = compute_gsr_features(readings)
    assert gsr.median_adc.available is False
    assert gsr.median_adc.value is None
    assert "insufficient_samples" in gsr.median_adc.flags


def test_gsr_features_carry_uncalibrated_flag():
    gsr = compute_gsr_features(series(3, gsr_adc=500))
    assert "gsr_adc_uncalibrated" in gsr.median_adc.flags


# ── accelerometer ────────────────────────────────────────────────────


def test_accel_stationary_gravity_mean_and_zero_variability():
    accel = compute_accel_features(series(5, ax=0.0, ay=0.0, az=9.81))
    assert accel.magnitude_mean.value == pytest.approx(9.81, abs=1e-6)
    assert accel.magnitude_std.available is True
    assert accel.magnitude_std.value == pytest.approx(0.0)
    assert accel.movement_detected.value == 0.0


def test_accel_variability_and_movement_detected():
    readings = []
    for i in range(6):
        az = 13.0 if i % 2 == 0 else 6.0
        readings.append(make_reading(1000 + i * 20, ax=0.0, ay=0.0, az=az))
    accel = compute_accel_features(readings)
    assert accel.magnitude_std.value > 0.5
    assert accel.movement_detected.value == 1.0
    assert "movement_high" in accel.movement_detected.flags


def test_accel_features_are_provisional():
    accel = compute_accel_features(series(5, ax=0.0, ay=0.0, az=9.81))
    assert accel.magnitude_mean.provisional is True
    assert "motion_sensor_scale_unverified" in accel.magnitude_mean.flags


def test_accel_magnitude_derived_when_missing_but_axes_present():
    readings = [
        RawReading(
            time_ms=1000 + i * 20, ir=118000, bpm=72.0, gsr_adc=500,
            ax=0.0, ay=0.0, az=9.81, gx=0.0, gy=0.0, gz=0.0,
            accel_magnitude=None, received_at_utc=_EPOCH, session_id="s",
        )
        for i in range(4)
    ]
    accel = compute_accel_features(readings)
    assert accel.magnitude_mean.value == pytest.approx(9.81, abs=1e-6)
    assert "accel_magnitude_derived" in accel.magnitude_mean.flags


def test_accel_insufficient_samples_unavailable():
    accel = compute_accel_features(series(2, ax=0.0, ay=0.0, az=9.81))
    assert accel.magnitude_mean.available is False
    assert accel.magnitude_mean.value is None


# ── gyroscope ────────────────────────────────────────────────────────


def test_gyro_zero_magnitude_is_genuine_zero():
    gyro = compute_gyro_features(series(5, gx=0.0, gy=0.0, gz=0.0))
    assert gyro.magnitude_mean.available is True
    assert gyro.magnitude_mean.value == pytest.approx(0.0)
    assert gyro.magnitude_std.value == pytest.approx(0.0)


def test_gyro_known_magnitude():
    gyro = compute_gyro_features(series(4, gx=0.1, gy=0.1, gz=0.1))
    assert gyro.magnitude_mean.value == pytest.approx(math.sqrt(0.03))


def test_gyro_provisional_and_insufficient():
    gyro = compute_gyro_features(series(5))
    assert "motion_sensor_scale_unverified" in gyro.magnitude_mean.flags
    small = compute_gyro_features(series(2))
    assert small.magnitude_mean.available is False


# ── window quality summary ───────────────────────────────────────────


def test_quality_missing_fraction_and_availability():
    readings = [
        make_reading(1000, bpm=80.0),
        make_reading(1020, bpm=None),
        make_reading(1040, bpm=82.0),
        make_reading(1060, bpm=83.0),
    ]
    q = summarize_window_quality(readings)
    assert q.n_total == 4
    assert q.missing_fraction.value == pytest.approx(0.25)
    assert q.bpm_availability.value == pytest.approx(0.75)
    assert q.accel_availability.value == pytest.approx(1.0)
    assert q.gyro_availability.value == pytest.approx(1.0)


def test_quality_stale_and_time_reset_counts():
    readings = [
        make_reading(1000),
        make_reading(1020),
        make_reading(5000),
        make_reading(100),
    ]
    q = summarize_window_quality(readings)
    assert q.stale_count == 1
    assert q.time_reset_count == 1


def test_quality_movement_contamination_flag():
    readings = []
    for i in range(6):
        az = 13.0 if i % 2 == 0 else 6.0
        readings.append(make_reading(1000 + i * 20, ax=0.0, ay=0.0, az=az))
    q = summarize_window_quality(readings)
    assert q.movement_contaminated is True
    assert "movement_contamination" in q.flags


def test_quality_empty_window():
    q = summarize_window_quality([])
    assert q.n_total == 0
    assert q.missing_fraction.available is False


# ── window orchestration ─────────────────────────────────────────────


def test_compute_window_features_bundles_all_groups():
    readings = series(5, bpm=80.0, gsr_adc=500)
    wf = compute_window_features(readings, window_index=0)
    assert isinstance(wf, WindowFeatures)
    assert isinstance(wf.heart_rate, HeartRateFeatures)
    assert isinstance(wf.accel, AccelFeatures)
    assert isinstance(wf.gyro, GyroFeatures)
    assert isinstance(wf.quality, WindowQualitySummary)
    assert wf.version == FEATURE_VERSION
    assert wf.meta.n_total == 5
    assert wf.meta.start_time_ms == 1000
    assert wf.meta.end_time_ms == 1080


def test_compute_windows_respects_window_size():
    readings = series(7, bpm=80.0)
    windows = compute_windows(readings, window_size=3)
    assert [w.meta.n_total for w in windows] == [3, 3, 1]
    assert [w.meta.window_index for w in windows] == [0, 1, 2]


def test_compute_windows_uses_config_default_window_size():
    readings = series(4, bpm=80.0)
    windows = compute_windows(readings, config={"window_size": 2})
    assert [w.meta.n_total for w in windows] == [2, 2]


def test_compute_windows_baseline_applied_to_each_window():
    baseline = [make_reading(0 + i * 20, gsr_adc=500) for i in range(3)]
    readings = [make_reading(1000 + i * 20, gsr_adc=600) for i in range(3)]
    windows = compute_windows(readings, baseline_readings=baseline)
    assert windows[0].gsr.baseline_adc.value == pytest.approx(500.0)
    assert windows[0].gsr.delta_adc.value == pytest.approx(100.0)


def test_raw_readings_are_not_mutated():
    readings = series(4, bpm=80.0)
    before = [r.to_dict() for r in readings]
    compute_windows(readings, window_size=2)
    after = [r.to_dict() for r in readings]
    assert before == after


def test_window_features_to_dict_contains_expected_keys():
    readings = series(4, bpm=80.0, gsr_adc=500)
    windows = compute_windows(readings, window_size=4, baseline_readings=readings)
    d = windows[0].to_dict()
    for key in (
        "window_index",
        "session_id",
        "start_time_ms",
        "end_time_ms",
        "n_total",
        "hr_median_bpm",
        "hr_valid_beat_count",
        "gsr_baseline_adc",
        "gsr_relative_change",
        "accel_magnitude_mean",
        "gyro_magnitude_mean",
        "missing_fraction",
        "bpm_availability",
        "stale_count",
        "movement_contaminated",
        "flags",
        "feature_version",
    ):
        assert key in d
    assert d["feature_version"] == FEATURE_VERSION


# ── CSV report + round trip ──────────────────────────────────────────


def test_write_features_csv_round_trip():
    readings = series(4, bpm=80.0, gsr_adc=500)
    windows = compute_windows(readings, window_size=2)
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "features.csv")
        write_features_csv(windows, out)
        assert os.path.exists(out)
        with open(out, newline="", encoding="utf-8") as f:
            lines = f.read().strip().splitlines()
    assert len(lines) == len(windows) + 1
    header = lines[0].split(",")
    assert "hr_median_bpm" in header
    assert "feature_version" in header


def test_feature_value_zero_vs_unavailable():
    zero = FeatureValue("x", 0.0, "unit", True, True)
    missing = FeatureValue("x", None, "unit", False, False)
    assert zero.is_zero() is True
    assert missing.is_zero() is False
