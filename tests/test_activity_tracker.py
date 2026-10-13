"""Tests for the live activity tracker (steps + stillness)."""

from types import SimpleNamespace

import pytest

from app.dashboard.activity_tracker import ActivityTracker, format_duration
from app.sensors.parser import ParseStatus, parse_line
from app.sensors.simulated import raw_reading_to_line, simulate_raw_readings
from app.sensors.sources import SimulatedSource


def _fake(accel_magnitude):
    return SimpleNamespace(accel_magnitude=accel_magnitude)


def test_baseline_scenario_counts_no_steps():
    tracker = ActivityTracker()
    base = 1_000.0
    for i, reading in enumerate(
        simulate_raw_readings("baseline", duration_seconds=20.0, sampling_rate_hz=25, seed=3)
    ):
        tracker.feed(reading, now=base + i * 0.04)
    summary = tracker.summary(now=base + 20.0)
    assert summary.samples == 500
    assert summary.steps == 0
    assert summary.moving is False


def test_walking_scenario_counts_steps():
    tracker = ActivityTracker()
    base = 1_000.0
    for i, reading in enumerate(
        simulate_raw_readings("walking", duration_seconds=20.0, sampling_rate_hz=25, seed=3)
    ):
        tracker.feed(reading, now=base + i * 0.04)
    summary = tracker.summary(now=base + 20.0)
    assert summary.samples == 500
    # ~1.6 steps/s for 20 s, but noise can merge edges - just require a
    # clearly non-zero, sane count.
    assert 10 <= summary.steps <= 50
    assert summary.moving is True


def test_motion_artifact_may_count_some_steps():
    tracker = ActivityTracker()
    base = 1_000.0
    for i, reading in enumerate(
        simulate_raw_readings("motion_artifact", duration_seconds=20.0, sampling_rate_hz=25, seed=3)
    ):
        tracker.feed(reading, now=base + i * 0.04)
    assert tracker.summary(now=base + 20.0).samples == 500


def test_rising_edge_counts_exactly_one_step():
    tracker = ActivityTracker()
    now = 1_000.0
    # Rising edge above step_threshold (1.1 m/s^2 deviation) -> 1 step.
    tracker.feed(_fake(9.81), now=now)
    tracker.feed(_fake(11.3), now=now + 0.5)
    # Still above threshold, no new rising edge -> no second step.
    tracker.feed(_fake(11.5), now=now + 0.7)
    # Drops below, then rises again -> second step.
    tracker.feed(_fake(10.0), now=now + 1.0)
    tracker.feed(_fake(11.4), now=now + 1.6)
    assert tracker.summary(now=now + 2.0).steps == 2


def test_cadence_cap_clamps_rapid_edges():
    tracker = ActivityTracker()
    now = 1_000.0
    tracker.feed(_fake(9.81), now=now)
    tracker.feed(_fake(11.5), now=now + 0.1)
    tracker.feed(_fake(9.9), now=now + 0.2)
    tracker.feed(_fake(11.6), now=now + 0.3)
    # Two rising edges 0.1s apart - under step_min_interval_seconds (0.28).
    assert tracker.summary(now=now + 1.0).steps == 1


def test_slow_edges_are_not_clamped():
    tracker = ActivityTracker()
    now = 1_000.0
    for t, magnitude in [(0.0, 9.81), (0.5, 11.5), (1.0, 9.9), (1.5, 11.6)]:
        tracker.feed(_fake(magnitude), now=now + t)
    assert tracker.summary(now=now + 2.0).steps == 2


def test_stillness_accrues_and_resets_on_movement():
    tracker = ActivityTracker()
    tracker.feed(_fake(11.5), now=1_000.0)  # movement at t=1000
    assert tracker.summary(now=1_000.0).sedentary_seconds is not None
    assert tracker.summary(now=1_010.0).sedentary_seconds == pytest.approx(10.0)
    assert tracker.summary(now=1_020.0).sedentary_seconds == pytest.approx(20.0)
    tracker.feed(_fake(11.8), now=1_025.0)  # movement resets the clock
    assert tracker.summary(now=1_026.0).sedentary_seconds == pytest.approx(1.0)
    assert tracker.summary(now=1_026.0).moving is True
    summary = tracker.summary(now=1_026.0 + 8.0)
    assert summary.moving is False


def test_movement_is_unknown_until_first_motion():
    tracker = ActivityTracker()
    summary = tracker.summary(now=1_000.0)
    assert summary.sedentary_seconds is None
    assert summary.last_movement_seconds_ago is None
    assert summary.moving is False


def test_stationary_breach_flag():
    tracker = ActivityTracker(config={"sedentary_warn_seconds": 5.0})
    tracker.feed(_fake(11.5), now=1_000.0)
    assert tracker.summary(now=1_004.0).stationary_breach is False
    assert tracker.summary(now=1_006.0).stationary_breach is True


def test_none_accel_magnitude_is_ignored():
    tracker = ActivityTracker()
    tracker.feed(None, now=1_000.0)
    tracker.feed(_fake(None), now=1_001.0)
    tracker.feed(_fake(11.5), now=1_002.0)
    tracker.feed(_fake(None), now=1_005.0)
    summary = tracker.summary(now=1_010.0)
    assert summary.samples == 1
    assert summary.steps == 1
    assert summary.sedentary_seconds is not None  # still advanced via movement


def test_reset_clears_state():
    tracker = ActivityTracker()
    tracker.feed(_fake(11.5), now=1_000.0)
    tracker.reset()
    summary = tracker.summary(now=1_000.0)
    assert summary.steps == 0
    assert summary.samples == 0
    assert summary.sedentary_seconds is None


def test_summary_to_dict_is_plain_data():
    tracker = ActivityTracker()
    tracker.feed(_fake(11.5), now=1_000.0)
    data = tracker.summary(now=1_000.0).to_dict()
    assert data["steps"] == 1
    assert data["samples"] == 1
    assert data["stationary_breach"] is False
    assert set(data) >= {"steps", "moving", "sedentary_seconds", "warn_seconds"}


def test_format_duration():
    assert format_duration(None) == "-"
    assert format_duration(5) == "5s"
    assert format_duration(60) == "1m 00s"
    assert format_duration(905) == "15m 05s"
    assert format_duration(3661) == "1h 1m"
    assert format_duration(-3) == "0s"


def test_raw_line_round_trips_through_parser():
    reading = simulate_raw_readings(
        "walking", duration_seconds=1.0, sampling_rate_hz=25, seed=3
    )[0]
    outcome = parse_line(raw_reading_to_line(reading), session_id="live", device="Sim")
    assert outcome.status == ParseStatus.OK
    parsed = outcome.reading
    assert parsed.accel_magnitude == pytest.approx(reading.accel_magnitude, abs=1e-4)
    assert parsed.bpm == pytest.approx(reading.bpm, abs=1e-2)
    assert parsed.ax == pytest.approx(reading.ax, abs=1e-4)
    assert parsed.az == pytest.approx(reading.az, abs=1e-4)


def test_simulated_source_validates_mode():
    with pytest.raises(ValueError):
        SimulatedSource("teleport")
    with pytest.raises(ValueError):
        SimulatedSource("")


def test_simulated_source_streams_contract_lines():
    source = SimulatedSource("sitting", sampling_rate_hz=100, seed=1)
    try:
        lines = [source.readline() for _ in range(5)]
    finally:
        source.close()
    assert all(line and line.endswith("\n") for line in lines)
    statuses = []
    for line in lines:
        statuses.append(parse_line(line, session_id="live", device="Sim").status)
    assert all(s == ParseStatus.OK for s in statuses)


def test_simulated_source_closed_returns_none():
    source = SimulatedSource("sitting", sampling_rate_hz=100, seed=1)
    source.close()
    assert source.readline() is None