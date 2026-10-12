"""
Tests for MindMitra sensor data quality and validation
=======================================================
Coverage for the modular quality checks in app/processing/quality.py:
missing/invalid readings, non-finite values, implausible ranges, GSR
rails, staleness, beat validity, and motion-sensor quality.

These checks annotate readings; they never mutate or drop raw data.
"""

from datetime import datetime, timezone

import pytest

from app.processing.quality import (
    CheckOutcome,
    MotionQuality,
    ReadingQuality,
    StreamQuality,
    assess_motion_window,
    assess_readings,
    assess_reading,
    check_accel_magnitude_consistency,
    check_beat_validity,
    check_gsr_rails,
    check_missing,
    check_motion_window,
    check_non_finite,
    check_ranges,
    check_staleness,
)
from app.sensors.parser import RawReading

NOW = datetime(2026, 10, 12, 12, 0, 0, tzinfo=timezone.utc)


def mk_reading(
    time_ms=1000,
    *,
    bpm=70.0,
    ir=118213,
    gsr_adc=501,
    ax=-0.40,
    ay=-4.11,
    az=9.24,
    gx=0.071,
    gy=0.143,
    gz=-0.044,
    accel_magnitude=10.13,
    received_at_utc=None,
    session_id="test",
    quality_flags=(),
    raw_line="",
):
    return RawReading(
        time_ms=time_ms,
        ir=ir,
        bpm=bpm,
        gsr_adc=gsr_adc,
        ax=ax,
        ay=ay,
        az=az,
        gx=gx,
        gy=gy,
        gz=gz,
        accel_magnitude=accel_magnitude,
        received_at_utc=received_at_utc or NOW,
        session_id=session_id,
        quality_flags=quality_flags,
        raw_line=raw_line,
    )


# ── Non-finite values ────────────────────────────────────────────────


class TestNonFinite:
    def test_finite_reading_passes(self):
        result = check_non_finite(mk_reading())
        assert result.name == "non_finite"
        assert result.passed is True
        assert result.flags == ()

    def test_nan_flags_the_field(self):
        r = mk_reading(bpm=float("nan"))
        result = check_non_finite(r)
        assert result.passed is False
        assert "non_finite:bpm" in result.flags

    def test_inf_flags_the_field(self):
        r = mk_reading(accel_magnitude=float("inf"))
        result = check_non_finite(r)
        assert result.passed is False
        assert "non_finite:accel_magnitude" in result.flags

    def test_multiple_non_finite_fields(self):
        r = mk_reading(bpm=float("nan"), gx=float("-inf"))
        assert set(check_non_finite(r).flags) == {"non_finite:bpm", "non_finite:gx"}

    def test_none_is_not_treated_as_non_finite(self):
        r = mk_reading(bpm=None)
        assert check_non_finite(r).passed is True


# ── Missing values ───────────────────────────────────────────────────


class TestMissing:
    def test_complete_reading_passes(self):
        result = check_missing(mk_reading())
        assert result.name == "missing"
        assert result.passed is True

    def test_none_bpm_is_missing(self):
        result = check_missing(mk_reading(bpm=None))
        assert result.passed is False
        assert "missing:bpm" in result.flags

    def test_none_gsr_is_missing(self):
        result = check_missing(mk_reading(gsr_adc=None))
        assert "missing:gsr_adc" in result.flags

    def test_multiple_missing_fields(self):
        r = mk_reading(bpm=None, az=None, gz=None)
        flags = set(check_missing(r).flags)
        assert flags == {"missing:bpm", "missing:az", "missing:gz"}


# ── Range / implausible values ───────────────────────────────────────


class TestRanges:
    def test_typical_reading_passes(self):
        result = check_ranges(mk_reading())
        assert result.name == "ranges"
        assert result.passed is True

    def test_bpm_out_of_range(self):
        assert "bpm_out_of_range" in check_ranges(mk_reading(bpm=500)).flags
        assert "bpm_out_of_range" in check_ranges(mk_reading(bpm=1e-9)).flags

    def test_zero_bpm_is_allowed_by_range(self):
        assert check_ranges(mk_reading(bpm=0.0)).passed is True

    def test_none_bpm_skipped_by_range(self):
        assert check_ranges(mk_reading(bpm=None)).passed is True

    def test_ir_out_of_range(self):
        assert "ir_out_of_range" in check_ranges(mk_reading(ir=-1)).flags
        assert "ir_out_of_range" in check_ranges(mk_reading(ir=262144)).flags

    def test_gsr_adc_out_of_range(self):
        assert "gsr_adc_out_of_range" in check_ranges(mk_reading(gsr_adc=-5)).flags
        assert "gsr_adc_out_of_range" in check_ranges(mk_reading(gsr_adc=5000)).flags

    def test_accel_axis_out_of_range(self):
        assert "ax_out_of_range" in check_ranges(mk_reading(ax=100.0)).flags
        assert "az_out_of_range" in check_ranges(mk_reading(az=-100.0)).flags

    def test_gyro_out_of_range(self):
        assert "gy_out_of_range" in check_ranges(mk_reading(gy=50.0)).flags

    def test_accel_magnitude_out_of_range(self):
        assert "accel_magnitude_out_of_range" in check_ranges(
            mk_reading(accel_magnitude=-1.0)
        ).flags
        assert "accel_magnitude_out_of_range" in check_ranges(
            mk_reading(accel_magnitude=200.0)
        ).flags

    def test_multiple_range_flags(self):
        flags = set(check_ranges(mk_reading(ir=300000, gz=99.0)).flags)
        assert {"ir_out_of_range", "gz_out_of_range"} <= flags


# ── GSR rails ────────────────────────────────────────────────────────


class TestGsrRails:
    def test_mid_range_passes(self):
        assert check_gsr_rails(mk_reading(gsr_adc=2048)).passed is True

    def test_low_rail(self):
        result = check_gsr_rails(mk_reading(gsr_adc=4))
        assert result.passed is False
        assert "gsr_adc_rail_low" in result.flags

    def test_high_rail(self):
        result = check_gsr_rails(mk_reading(gsr_adc=4092))
        assert "gsr_adc_rail_high" in result.flags

    def test_empty_is_not_rail(self):
        assert check_gsr_rails(mk_reading(gsr_adc=None)).passed is True


# ── Acceleration magnitude consistency ───────────────────────────────


class TestAccelMagnitudeConsistency:
    def test_consistent_passes(self):
        # sqrt(0.16 + 16.89 + 85.38) ~= 10.12, stored magnitude 10.13
        result = check_accel_magnitude_consistency(mk_reading())
        assert result.name == "accel_magnitude_consistency"
        assert result.passed is True

    def test_inconsistent_fails(self):
        r = mk_reading(ax=0.0, ay=0.0, az=9.81, accel_magnitude=100.0)
        result = check_accel_magnitude_consistency(r)
        assert result.passed is False
        assert "accel_magnitude_inconsistent" in result.flags

    def test_insufficient_axes_passes(self):
        r = mk_reading(az=None, accel_magnitude=9.81)
        assert check_accel_magnitude_consistency(r).passed is True


# ── Beat validity ────────────────────────────────────────────────────


class TestBeatValidity:
    def test_valid_bpm_passes(self):
        assert check_beat_validity(mk_reading(bpm=72.0)).passed is True

    def test_none_bpm_unavailable(self):
        result = check_beat_validity(mk_reading(bpm=None))
        assert result.passed is False
        assert "bpm_unavailable" in result.flags

    def test_zero_bpm_unavailable(self):
        # Firmware reports 0 when no recent valid beat detected.
        result = check_beat_validity(mk_reading(bpm=0.0))
        assert "bpm_unavailable" in result.flags


# ── Staleness ────────────────────────────────────────────────────────


class TestStaleness:
    def test_no_previous_passes(self):
        assert check_staleness(None, mk_reading(time_ms=1000)).passed is True

    def test_expected_gap_passes(self):
        prev = mk_reading(time_ms=1000)
        cur = mk_reading(time_ms=1020)
        assert check_staleness(prev, cur).passed is True

    def test_large_gap_is_stale(self):
        prev = mk_reading(time_ms=1000)
        cur = mk_reading(time_ms=9000)  # 8 s gap > stale_gap_ms
        result = check_staleness(prev, cur)
        assert result.passed is False
        assert "stale_data" in result.flags

    def test_time_ms_reset_is_detected(self):
        prev = mk_reading(time_ms=5000)
        cur = mk_reading(time_ms=120)  # went backwards != reset semantics
        result = check_staleness(prev, cur)
        assert "time_ms_reset" in result.flags


# ── Motion quality (window) ──────────────────────────────────────────


def still_window(n=10, magnitude=9.81, gyro=0.05):
    out = []
    for i in range(n):
        out.append(
            mk_reading(
                time_ms=1000 + i * 50,
                ax=0.0,
                ay=0.0,
                az=magnitude,
                accel_magnitude=magnitude,
                gx=gyro,
                gy=gyro,
                gz=gyro,
            )
        )
    return out


def moving_window(n=10):
    out = []
    for i in range(n):
        mag = 9.81 + (3.0 if i % 2 else -3.0)
        out.append(
            mk_reading(
                time_ms=1000 + i * 50,
                ax=mag,
                ay=0.0,
                az=0.0,
                accel_magnitude=abs(mag),
                gx=0.05,
                gy=0.05,
                gz=0.05,
            )
        )
    return out


class TestMotionWindow:
    def test_still_gravity_passes(self):
        result = check_motion_window(still_window())
        assert result.name == "motion_window"
        assert result.passed is True

    def test_still_but_gravity_wrong(self):
        result = check_motion_window(still_window(magnitude=6.0))
        assert result.passed is False
        assert "gravity_sanity_failed" in result.flags

    def test_movement_detected(self):
        result = check_motion_window(moving_window())
        assert "movement_high" in result.flags

    def test_gyro_bias_suspected_in_still_window(self):
        result = check_motion_window(still_window(gyro=2.0))
        assert "gyro_bias_suspected" in result.flags

    def test_insufficient_samples(self):
        result = check_motion_window(still_window(n=2))
        assert result.passed is False
        assert "insufficient_motion_samples" in result.flags

    def test_empty_window(self):
        assert "insufficient_motion_samples" in check_motion_window([]).flags


# ── Orchestration ────────────────────────────────────────────────────


class TestAssessReading:
    def test_good_reading_passes(self):
        q = assess_reading(mk_reading())
        assert isinstance(q, ReadingQuality)
        assert q.passed is True
        assert q.flags == ()

    def test_check_names_present(self):
        q = assess_reading(mk_reading())
        names = {c.name for c in q.checks}
        assert {
            "non_finite",
            "missing",
            "beat_validity",
            "ranges",
            "gsr_rails",
            "accel_magnitude_consistency",
            "staleness",
        } <= names

    def test_all_checks_are_outcomes(self):
        q = assess_reading(mk_reading())
        assert all(isinstance(c, CheckOutcome) for c in q.checks)

    def test_flags_aggregated(self):
        q = assess_reading(mk_reading(bpm=None, gsr_adc=4092))
        assert {"bpm_unavailable", "missing:bpm", "gsr_adc_rail_high"} <= set(q.flags)
        assert q.passed is False

    def test_metadata_preserved(self):
        q = assess_reading(mk_reading(time_ms=777, session_id="s-x"))
        assert q.time_ms == 777
        assert q.session_id == "s-x"
        assert q.received_at_utc == NOW

    def test_staleness_uses_previous(self):
        prev = mk_reading(time_ms=1000)
        cur = mk_reading(time_ms=9001)
        q = assess_reading(cur, previous=prev)
        assert "stale_data" in q.flags


class TestAssessReadings:
    def test_returns_stream_quality(self):
        sq = assess_readings([mk_reading(time_ms=1000), mk_reading(time_ms=1020)])
        assert isinstance(sq, StreamQuality)
        assert len(sq.readings) == 2
        assert all(isinstance(r, ReadingQuality) for r in sq.readings)

    def test_empty_stream(self):
        sq = assess_readings([])
        assert sq.readings == ()
        assert sq.motion_windows == ()

    def test_motion_windows_are_motion_quality(self):
        sq = assess_readings(still_window(n=60), window_size=50)
        assert len(sq.motion_windows) == 2
        assert all(isinstance(w, MotionQuality) for w in sq.motion_windows)

    def test_staleness_between_consecutive_readings(self):
        readings = [
            mk_reading(time_ms=1000),
            mk_reading(time_ms=11000),  # stale gap
            mk_reading(time_ms=11020),
        ]
        sq = assess_readings(readings)
        assert "stale_data" in sq.readings[1].flags
        assert sq.readings[2].flags == ()


# ── Thresholds come from config and can be overridden ────────────────


class TestLimitsOverride:
    def test_override_bpm_range(self):
        r = mk_reading(bpm=30.0)
        assert check_ranges(r).passed is True
        limits = {"bpm_min": 40.0, "bpm_max": 60.0}
        result = check_ranges(r, limits=limits)
        assert "bpm_out_of_range" in result.flags

    def test_override_stale_gap(self):
        prev = mk_reading(time_ms=1000)
        cur = mk_reading(time_ms=1050)
        limits = {"stale_gap_ms": 10}
        assert "stale_data" in check_staleness(prev, cur, limits=limits).flags

    def test_assess_reading_uses_limits(self):
        r = mk_reading(bpm=30.0)
        limits = {"bpm_min": 40.0, "bpm_max": 60.0}
        assert "bpm_out_of_range" in assess_reading(r, limits=limits).flags