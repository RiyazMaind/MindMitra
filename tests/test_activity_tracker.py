"""Tests for the live activity tracker (steps + movement + study session).

Movement windows are exercised with small (1-5 s) configurations over
synthetic timestamps, mirroring tests/test_movement_classifier.py.
"""

from __future__ import annotations

import math
from types import SimpleNamespace

import pytest

from app.dashboard.activity_tracker import ActivityTracker, format_duration
from app.processing.movement import DataStatus, MovementState
from app.sensors.parser import ParseStatus, parse_line
from app.sensors.simulated import raw_reading_to_line, simulate_raw_readings
from app.sensors.sources import SimulatedSource

GRAVITY = 9.81
RATE = 25

# Small-window config (see docs/MOVEMENT_SESSION.md for production values).
FAST = {
    "window_seconds": 1.0,
    "evaluation_step_seconds": 1.0,
    "expected_rate_hz": float(RATE),
    "min_samples": 10,
    "min_coverage": 0.5,
    "sample_active_threshold": 0.5,
    "intensity_threshold": 0.6,
    "active_fraction_min": 0.30,
    "confirm_windows": 2,
    "release_windows": 2,
    "stale_after_seconds": 5.0,
}


def _fake(accel_magnitude):
    """Magnitude-only reading (step-counter path; no axes for the classifier)."""
    return SimpleNamespace(accel_magnitude=accel_magnitude)


def _reading(motion_x: float = 0.0, mag=None):
    """Full reading: horizontal motion on x, gravity on z."""
    ax, ay, az = motion_x, 0.0, GRAVITY
    magnitude = (
        math.sqrt(ax * ax + ay * ay + az * az) if mag is None else mag
    )
    return SimpleNamespace(
        ax=ax, ay=ay, az=az, gx=0.0, gy=0.0, gz=0.0,
        accel_magnitude=magnitude,
    )


def _still(t: float) -> float:
    return 0.0


def _oscillate(amp: float = 2.0, hz: float = 1.6):
    return lambda t: amp * math.sin(2.0 * math.pi * hz * t)


def _burst(amp: float = 2.0, period: float = 1.0, length: float = 0.4):
    return lambda t: amp if (t % period) < length else 0.0


def _feed(tracker: ActivityTracker, start: float, seconds: float, signal) -> float:
    """Feed signal samples over [start, start+seconds] (endpoint included)."""
    n = int(round(seconds * RATE))
    for i in range(n + 1):
        offset = i / RATE
        tracker.feed(_reading(signal(offset)), now=start + offset)
    return start + seconds


# ── steps (unchanged debounce semantics) ─────────────────────────────


def test_baseline_scenario_counts_no_steps():
    tracker = ActivityTracker(config=FAST)
    base = 1_000.0
    for i, reading in enumerate(
        simulate_raw_readings("baseline", duration_seconds=20.0, sampling_rate_hz=RATE, seed=3)
    ):
        tracker.feed(reading, now=base + i * 0.04)
    summary = tracker.summary(now=base + 20.0)
    assert summary.samples == 500
    assert summary.steps == 0
    assert summary.moving is False
    # Quiet desk time: classified LOW_MOVEMENT, session accrues (~t=1..20).
    assert summary.movement_state is MovementState.LOW_MOVEMENT
    assert summary.data_status is DataStatus.OK
    assert summary.sedentary_seconds == pytest.approx(19.0)
    assert summary.interval_id == 0
    assert summary.posture_confirmed is False


def test_walking_scenario_counts_steps_and_resets_session():
    tracker = ActivityTracker(config=FAST)
    base = 1_000.0
    for i, reading in enumerate(
        simulate_raw_readings("walking", duration_seconds=20.0, sampling_rate_hz=RATE, seed=3)
    ):
        tracker.feed(reading, now=base + i * 0.04)
    summary = tracker.summary(now=base + 20.0)
    assert summary.samples == 500
    # ~1.6 steps/s for 20 s, but noise can merge edges - just require a
    # clearly non-zero, sane count.
    assert 10 <= summary.steps <= 50
    assert summary.moving is True
    # Confirmed sustained activity: session restarted, not accruing.
    assert summary.movement_state is MovementState.SUSTAINED_ACTIVITY
    assert summary.interval_id == 1
    assert summary.sedentary_seconds == pytest.approx(0.0)
    assert summary.reminder_fired is False


def test_motion_artifact_may_count_some_steps():
    tracker = ActivityTracker(config=FAST)
    base = 1_000.0
    for i, reading in enumerate(
        simulate_raw_readings("motion_artifact", duration_seconds=20.0, sampling_rate_hz=RATE, seed=3)
    ):
        tracker.feed(reading, now=base + i * 0.04)
    assert tracker.summary(now=base + 20.0).samples == 500


def test_rising_edge_counts_exactly_one_step():
    tracker = ActivityTracker(config={"movement_min_duration_seconds": 0.0})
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


def test_steps_last_minute_ignores_older_steps():
    tracker = ActivityTracker(config={"movement_min_duration_seconds": 0.0})
    now = 1_000.0
    tracker.feed(_fake(9.81), now=now)
    tracker.feed(_fake(11.5), now=now + 0.5)  # step, then ages out of the minute
    tracker.feed(_fake(9.9), now=now + 70.0)
    tracker.feed(_fake(11.6), now=now + 70.5)  # step inside the last minute
    summary = tracker.summary(now=now + 71.0)
    assert summary.steps == 2
    assert summary.steps_last_minute == 1
    assert summary.to_dict()["steps_last_minute"] == 1
    tracker.reset()
    assert tracker.summary(now=now + 71.0).steps_last_minute == 0


def test_cadence_cap_clamps_rapid_edges():
    tracker = ActivityTracker(config={"movement_min_duration_seconds": 0.0})
    now = 1_000.0
    tracker.feed(_fake(9.81), now=now)
    tracker.feed(_fake(11.5), now=now + 0.1)
    tracker.feed(_fake(9.9), now=now + 0.2)
    tracker.feed(_fake(11.6), now=now + 0.3)
    # Two rising edges 0.1s apart - under step_min_interval_seconds (0.28).
    assert tracker.summary(now=now + 1.0).steps == 1


def test_slow_edges_are_not_clamped():
    tracker = ActivityTracker(config={"movement_min_duration_seconds": 0.0})
    now = 1_000.0
    for t, magnitude in [(0.0, 9.81), (0.5, 11.5), (1.0, 9.9), (1.5, 11.6)]:
        tracker.feed(_fake(magnitude), now=now + t)
    assert tracker.summary(now=now + 2.0).steps == 2


# ── study-session timer integration ──────────────────────────────────


def test_typing_scenario_never_resets_session():
    """Brief typing bursts are not sustained activity: one interval, session grows."""
    tracker = ActivityTracker(
        config=dict(FAST, window_seconds=5.0, evaluation_step_seconds=5.0)
    )
    base = 1_000.0
    readings = simulate_raw_readings(
        "typing", duration_seconds=30.0, sampling_rate_hz=RATE, seed=3
    )
    for i, reading in enumerate(readings):
        tracker.feed(reading, now=base + i * 0.04)
        # Mid-stream check: no reset happened while typing continued.
        mid = tracker.summary(now=base + i * 0.04)
        assert mid.interval_id == 0
    summary = tracker.summary(now=base + 30.0)
    assert summary.movement_state is not MovementState.SUSTAINED_ACTIVITY
    assert summary.interval_id == 0  # never reset
    assert summary.moving is False
    # Session accrues from the first LOW window (t=+5 s) to the end.
    assert summary.sedentary_seconds == pytest.approx(25.0)


def test_brief_wrist_movement_does_not_reset_session():
    """A short wrist spike may read BRIEF_MOVEMENT but never resets the timer."""
    tracker = ActivityTracker(config=FAST)
    _feed(tracker, 1_000.0, 3.0, _still)
    assert tracker.summary(now=1_003.0).sedentary_seconds == pytest.approx(2.0)
    # One 0.4 s wrist spike: one ACTIVE window -> BRIEF, then quiet again.
    _feed(tracker, 1_003.0, 1.0, _burst())
    during = tracker.summary(now=1_004.0)
    assert during.movement_state is MovementState.BRIEF_MOVEMENT
    assert during.moving is True
    assert during.sedentary_seconds == pytest.approx(3.0)  # still accruing
    _feed(tracker, 1_004.0, 4.0, _still)
    summary = tracker.summary(now=1_008.0)
    assert summary.movement_state is MovementState.LOW_MOVEMENT
    assert summary.interval_id == 0  # never reset
    assert summary.sedentary_seconds == pytest.approx(7.0)  # continuous
    assert summary.steps == 0  # brief motion also never counted as steps


def test_stillness_accrues_session():
    tracker = ActivityTracker(config=FAST)
    _feed(tracker, 1_000.0, 4.0, _still)
    summary = tracker.summary(now=1_004.0)
    assert summary.sedentary_seconds == pytest.approx(3.0)
    assert summary.moving is False
    assert summary.reminder_fired is False
    assert summary.window is not None
    assert summary.window.coverage >= 0.5


def test_sustained_activity_starts_new_interval():
    tracker = ActivityTracker(config=FAST)
    _feed(tracker, 1_000.0, 3.0, _still)
    assert tracker.summary(now=1_003.0).sedentary_seconds == pytest.approx(2.0)
    _feed(tracker, 1_003.0, 2.0, _oscillate())  # 2 ACTIVE windows -> SUSTAINED
    moved = tracker.summary(now=1_005.0)
    assert moved.movement_state is MovementState.SUSTAINED_ACTIVITY
    assert moved.moving is True
    assert moved.interval_id == 1
    assert moved.sedentary_seconds == pytest.approx(0.0)  # new interval at 0
    # Sitting again: after release hysteresis the new interval accrues.
    _feed(tracker, 1_005.0, 3.0, _still)
    settled = tracker.summary(now=1_008.0)
    assert settled.movement_state is MovementState.LOW_MOVEMENT
    assert settled.interval_id == 1
    assert settled.sedentary_seconds == pytest.approx(1.0)


def test_stale_sensor_holds_session_and_resume_continues():
    """Outage holds the timer at the last evidence point; resume adds to it."""
    tracker = ActivityTracker(config=FAST)
    _feed(tracker, 1_000.0, 4.0, _still)  # session = 3.0 at t=4
    stale = tracker.summary(now=1_014.0)  # 10 s of silence
    assert stale.data_status is DataStatus.STALE
    assert stale.movement_state is MovementState.UNKNOWN
    assert stale.moving is False
    assert stale.sedentary_seconds == pytest.approx(3.0)  # held, not 13
    # Data resumes (gap > stale_after resets window evidence, not the timer).
    _feed(tracker, 1_014.0, 3.0, _still)
    resumed = tracker.summary(now=1_017.0)
    assert resumed.data_status is DataStatus.OK
    assert resumed.movement_state is MovementState.LOW_MOVEMENT
    assert resumed.interval_id == 0
    assert resumed.sedentary_seconds == pytest.approx(5.0)  # 3 held + 2 new


def test_reminder_fires_once_per_interval():
    tracker = ActivityTracker(config=dict(FAST, break_reminder_seconds=6.0))
    _feed(tracker, 1_000.0, 11.0, _still)  # session = 10 s; fires at 6 s
    fired = tracker.summary(now=1_011.0)
    assert fired.reminder_fired is True
    assert fired.stationary_breach is True  # legacy alias
    assert fired.warn_seconds == 6.0
    # Sitting on: still exactly once for this interval.
    _feed(tracker, 1_011.0, 3.0, _still)
    assert tracker.summary(now=1_014.0).reminder_fired is True
    assert tracker.session.reminder_count == 1
    # Stand up and walk: new interval re-arms the reminder.
    _feed(tracker, 1_014.0, 3.0, _oscillate())
    reset = tracker.summary(now=1_017.0)
    assert reset.movement_state is MovementState.SUSTAINED_ACTIVITY
    assert reset.interval_id == 1
    assert reset.reminder_fired is False
    # Sit again for another full interval: second reminder.
    _feed(tracker, 1_017.0, 9.0, _still)
    second = tracker.summary(now=1_026.0)
    assert second.reminder_fired is True
    assert second.interval_id == 1
    assert tracker.session.reminder_count == 2


def test_unknown_until_first_window_is_not_sitting():
    tracker = ActivityTracker(config=FAST)
    tracker.feed(_reading(0.0), now=1_000.0)  # one sample: no window yet
    summary = tracker.summary(now=1_000.5)
    assert summary.movement_state is MovementState.UNKNOWN
    assert summary.sedentary_seconds is None  # no claim either way
    assert summary.moving is False


def test_missing_data_is_unknown_not_sitting():
    tracker = ActivityTracker(config=FAST)
    summary = tracker.summary(now=1_000.0)
    assert summary.data_status is DataStatus.MISSING
    assert summary.movement_state is MovementState.UNKNOWN
    assert summary.sedentary_seconds is None
    assert summary.moving is False
    assert summary.stationary_breach is False


def test_none_accel_magnitude_is_ignored():
    """Missing motion values never count as samples, steps, or stillness."""
    tracker = ActivityTracker(
        config=dict(FAST, movement_min_duration_seconds=0.0)
    )
    tracker.feed(None, now=1_000.0)
    tracker.feed(_fake(None), now=1_000.5)
    tracker.feed(_fake(9.81), now=1_001.0)
    tracker.feed(_fake(11.5), now=1_001.5)  # rising edge -> step
    tracker.feed(_fake(10.0), now=1_002.0)
    tracker.feed(_fake(11.5), now=1_002.5)
    summary = tracker.summary(now=1_003.0)
    assert summary.samples == 4  # the None reads were skipped
    assert summary.steps == 2
    # Sparse magnitude-only samples never build a movement window, so the
    # session stays unknown rather than claiming sitting time.
    assert summary.movement_state is MovementState.UNKNOWN
    assert summary.sedentary_seconds is None


def test_reset_clears_state():
    tracker = ActivityTracker(config=FAST)
    _feed(tracker, 1_000.0, 2.0, _still)
    tracker.feed(_fake(11.5), now=1_002.0)
    tracker.reset()
    summary = tracker.summary(now=1_002.0)
    assert summary.steps == 0
    assert summary.samples == 0
    assert summary.sedentary_seconds is None
    assert summary.movement_state is MovementState.UNKNOWN
    assert summary.data_status is DataStatus.MISSING
    assert summary.interval_id == 0
    assert summary.reminder_fired is False


def test_summary_to_dict_is_plain_data():
    tracker = ActivityTracker(config={"movement_min_duration_seconds": 0.0})
    tracker.feed(_fake(11.5), now=1_000.0)
    data = tracker.summary(now=1_000.0).to_dict()
    assert data["steps"] == 1
    assert data["samples"] == 1
    assert data["stationary_breach"] is False
    assert data["movement_state"] == MovementState.UNKNOWN.value
    assert data["data_status"] == DataStatus.OK.value
    assert data["window"] is None
    assert data["reminder_fired"] is False
    assert data["interval_id"] == 0
    assert data["posture_confirmed"] is False
    assert set(data) >= {"steps", "moving", "sedentary_seconds", "warn_seconds"}


def test_format_duration():
    assert format_duration(None) == "-"
    assert format_duration(5) == "5s"
    assert format_duration(60) == "1m 00s"
    assert format_duration(905) == "15m 05s"
    assert format_duration(3661) == "1h 1m"
    assert format_duration(-3) == "0s"


# ── live-stream contract round trip ──────────────────────────────────


def test_raw_line_round_trips_through_parser():
    reading = simulate_raw_readings(
        "walking", duration_seconds=1.0, sampling_rate_hz=RATE, seed=3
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


def test_simulated_source_streams_typing_lines():
    source = SimulatedSource("typing", sampling_rate_hz=100, seed=1)
    try:
        lines = [source.readline() for _ in range(5)]
    finally:
        source.close()
    assert all(line and line.endswith("\n") for line in lines)
    statuses = [
        parse_line(line, session_id="live", device="Sim").status for line in lines
    ]
    assert all(s == ParseStatus.OK for s in statuses)


def test_simulated_source_closed_returns_none():
    source = SimulatedSource("sitting", sampling_rate_hz=100, seed=1)
    source.close()
    assert source.readline() is None
