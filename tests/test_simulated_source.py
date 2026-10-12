"""Tests for the simulator -> ESP32-contract adapter."""

import math
from datetime import timezone

import pytest

from app.config import VALID_SCENARIOS
from app.processing.features import compute_gsr_baseline, compute_window_features
from app.sensors.simulated import (
    GRAVITY,
    GSR_ADC_PER_US,
    simulate_raw_readings,
    to_raw_readings,
)
from app.sensors.simulator import SensorSimulator


def _window(scenario, **kwargs):
    return simulate_raw_readings(
        scenario,
        duration_seconds=kwargs.pop("duration_seconds", 5.0),
        sampling_rate_hz=kwargs.pop("sampling_rate_hz", 25),
        seed=kwargs.pop("seed", 42),
        session_id="sess-sim",
        **kwargs,
    )


def test_converts_readings_one_to_one():
    sim = SensorSimulator(scenario="baseline", seed=1)
    samples = sim.generate(duration_seconds=2)
    raw = to_raw_readings(samples, session_id="s")
    assert len(raw) == len(samples)


def test_bpm_maps_heart_rate():
    sim = SensorSimulator(scenario="normal", seed=5)
    samples = sim.generate(duration_seconds=2)
    raw = to_raw_readings(samples)
    assert raw[0].bpm == pytest.approx(samples[0].heart_rate)
    assert all(r.bpm is not None and r.bpm > 0 for r in raw)


def test_gsr_maps_to_plausible_adc_range():
    readings = _window("elevated")
    for r in readings:
        assert 0 < r.gsr_adc < 4095
    assert readings[0].gsr_adc > 0


def test_gsr_scale_constant_applied():
    sim = SensorSimulator(scenario="baseline", seed=3)
    sample = sim.generate(duration_seconds=0.04)[0]
    raw = to_raw_readings([sample])[0]
    assert raw.gsr_adc == round(sample.gsr * GSR_ADC_PER_US)


def test_time_ms_is_relative_and_monotonic():
    readings = _window("baseline")
    assert readings[0].time_ms == 0
    times = [r.time_ms for r in readings]
    assert times == sorted(times)
    assert times[-1] > 0


def test_start_time_offset_applied():
    readings = _window("baseline", start_time_ms=1000)
    assert readings[0].time_ms == 1000


def test_accel_magnitude_consistent_with_axes():
    readings = _window("motion_artifact")
    for r in readings:
        computed = math.sqrt(r.ax * r.ax + r.ay * r.ay + r.az * r.az)
        assert abs(r.accel_magnitude - computed) < 0.5
        assert r.az == pytest.approx(GRAVITY)


def test_received_at_is_timezone_aware():
    readings = _window("baseline")
    assert all(r.received_at_utc.tzinfo is not None for r in readings)


def test_non_positive_bpm_becomes_none():
    class _Fake:
        def __init__(self):
            from datetime import datetime

            self.timestamp = datetime(2026, 1, 1)
            self.heart_rate = 0.0
            self.gsr = 5.0
            self.motion = 0.05

    raw = to_raw_readings([_Fake()])
    assert raw[0].bpm is None


@pytest.mark.parametrize("scenario", VALID_SCENARIOS)
def test_adapter_output_feeds_feature_layer(scenario):
    readings = _window(scenario, duration_seconds=4.0)
    baseline = compute_gsr_baseline(readings)
    window = compute_window_features(
        readings,
        window_index=0,
        baseline_adc=baseline.value if baseline.available else None,
    )
    assert window.meta.n_total == len(readings)
    assert window.heart_rate.median_bpm.available
    assert window.gsr.median_adc.available


def test_motion_artifact_window_is_flagged_moving():
    readings = _window("motion_artifact", duration_seconds=20.0)
    window = compute_window_features(readings, window_index=0)
    assert window.quality.movement_contaminated is True


def test_baseline_window_is_not_moving():
    readings = _window("baseline", duration_seconds=20.0)
    window = compute_window_features(readings, window_index=0)
    assert window.quality.movement_contaminated is False


def test_sampling_rate_sets_sample_count():
    readings = _window("baseline", duration_seconds=4.0, sampling_rate_hz=10)
    assert len(readings) == 40


def test_deterministic_for_seed():
    a = _window("relaxation", seed=7)
    b = _window("relaxation", seed=7)
    fields = ("time_ms", "ir", "bpm", "gsr_adc", "ax", "ay", "az",
              "accel_magnitude")
    for ra, rb in zip(a, b):
        for name in fields:
            assert getattr(ra, name) == getattr(rb, name)


def test_empty_input_returns_empty_list():
    assert to_raw_readings([]) == []
