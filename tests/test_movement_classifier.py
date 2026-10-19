"""Tests for the rolling-window movement classifier (app/processing/movement.py).

Timestamps are synthetic (host monotonic seconds) so windows are exercised
without waiting in real time.  ``FAST`` shrinks the 30 s production window
to keep tests quick while leaving the algorithm unchanged.
"""

from __future__ import annotations

import math
from types import SimpleNamespace

import pytest

from app.processing.movement import (
    DataStatus,
    MovementClassifier,
    MovementState,
    WindowLevel,
)

GRAVITY = 9.81
RATE = 25  # Hz, matches the firmware stream
DT = 1.0 / RATE

# Small-window config: same structure as production (config.MOVEMENT),
# faster cadence and slightly relaxed thresholds (documented margins).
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


def _reading(motion_x: float = 0.0, gyro=(0.0, 0.0, 0.0), mag=None):
    """One accel/gyro reading: horizontal motion on x, gravity on z."""
    ax, ay, az = motion_x, 0.0, GRAVITY
    magnitude = (
        math.sqrt(ax * ax + ay * ay + az * az) if mag is None else mag
    )
    return SimpleNamespace(
        ax=ax, ay=ay, az=az,
        gx=gyro[0], gy=gyro[1], gz=gyro[2],
        accel_magnitude=magnitude,
    )


def _still(t: float) -> float:
    return 0.0


def _oscillate(amp: float = 2.0, hz: float = 1.6):
    """Walking-like acceleration that oscillates around zero mean."""
    return lambda t: amp * math.sin(2.0 * math.pi * hz * t)


def _burst(amp: float = 2.0, period: float = 1.0, length: float = 0.4):
    """Brief hand movement: ``amp`` for ``length`` s every ``period`` s."""
    return lambda t: amp if (t % period) < length else 0.0


def _feed(
    classifier: MovementClassifier,
    start: float,
    seconds: float,
    signal,
    rate: int = RATE,
) -> float:
    """Feed ``signal(t_offset) -> motion_x`` samples over ``[start, start+seconds]``.

    The endpoint is included so samples land exactly on evaluation-step
    boundaries (evaluations only fire from within ``feed``).
    Returns the end time.
    """
    n = int(round(seconds * rate))
    for i in range(n + 1):
        offset = i / rate
        classifier.feed(_reading(signal(offset)), now=start + offset)
    return start + seconds


def _slow_feed(
    classifier: MovementClassifier,
    start: float,
    seconds: float,
    signal,
    dt: float,
) -> float:
    """Feed at a fixed irregular step ``dt`` (handles non-25 Hz streams)."""
    t = start
    end = start + seconds
    while t <= end:
        classifier.feed(_reading(signal(t - start)), now=t)
        t += dt
    return t


# ── state, status, and initial conditions ────────────────────────────


def test_initial_state_is_unknown_and_data_missing():
    classifier = MovementClassifier(config=FAST)
    summary = classifier.summary(now=1_000.0)
    assert summary["state"] is MovementState.UNKNOWN
    assert summary["data_status"] is DataStatus.MISSING
    assert summary["last_window"] is None


def test_still_stream_settles_to_low_movement():
    classifier = MovementClassifier(config=FAST)
    _feed(classifier, 1_000.0, 3.0, _still)
    summary = classifier.summary(now=1_003.0)
    assert summary["data_status"] is DataStatus.OK
    assert summary["state"] is MovementState.LOW_MOVEMENT
    assert summary["last_window"].level is WindowLevel.LOW
    assert summary["last_window"].coverage >= 0.5


def test_irregular_sampling_intervals_are_handled():
    classifier = MovementClassifier(config=FAST)
    # Alternating 20/60 ms gaps: mean rate is still 25 Hz, but sampling
    # is not perfectly uniform.
    t, i = 1_000.0, 0
    while t < 1_003.0:
        classifier.feed(_reading(_still(t)), now=t)
        t += 0.02 if i % 2 == 0 else 0.06
        i += 1
    assert classifier.summary(now=1_003.0)["state"] is MovementState.LOW_MOVEMENT


# ── brief movement is ignored ────────────────────────────────────────


def test_brief_wrist_spike_window_is_brief_then_returns_low():
    classifier = MovementClassifier(config=FAST)
    _feed(classifier, 1_000.0, 3.0, _still)  # settled LOW
    # One 0.4 s wrist spike fills one window with activity ...
    _feed(classifier, 1_003.0, 1.0, _burst(amp=2.0, period=1.0, length=0.4))
    states = [classifier.state]
    # ... then quiet again: hysteresis releases after release_windows.
    _feed(classifier, 1_004.0, 3.0, _still)
    states.append(classifier.state)
    assert classifier.state is MovementState.LOW_MOVEMENT
    assert MovementState.SUSTAINED_ACTIVITY not in states
    assert states[0] in (
        MovementState.BRIEF_MOVEMENT,
        MovementState.LOW_MOVEMENT,
    )


def test_single_acceleration_spike_is_never_walking():
    classifier = MovementClassifier(config=FAST)
    _feed(classifier, 1_000.0, 3.0, _still)
    # A single huge sample (e.g. the device being set down).
    classifier.feed(_reading(25.0), now=1_003.04)
    # Feed until the window containing the spike has been evaluated.
    _feed(classifier, 1_003.04, 1.0, _still)
    window = classifier.last_window
    assert window.dyn_peak >= 15.0  # the spike was seen ...
    assert window.level is WindowLevel.LOW  # ... but did not fill the window
    # The classifier never mistakes it for walking, now or later.
    _feed(classifier, 1_004.04, 3.0, _still)
    assert classifier.state is not MovementState.SUSTAINED_ACTIVITY
    assert classifier.state is MovementState.LOW_MOVEMENT


def test_typing_bursts_stay_low_movement():
    classifier = MovementClassifier(config=FAST)
    # Warm-up on quiet samples so the gravity seed is not taken from a
    # burst (as in production, where classification starts before typing).
    _feed(classifier, 1_000.0, 2.0, _still)
    # 0.15 s hand bursts every 1 s: 15% duty - below both the active
    # fraction (0.30) and the intensity gate over each 1 s window.
    levels = []
    for k in range(4):
        _feed(classifier, 1_002.0 + k, 1.0, _burst(length=0.15))
        levels.append(classifier.last_window.level)
    assert levels == [WindowLevel.LOW] * 4
    assert classifier.state is MovementState.LOW_MOVEMENT


# ── sustained activity + confirmation + hysteresis ───────────────────


def test_sustained_activity_needs_consecutive_active_windows():
    classifier = MovementClassifier(config=FAST)
    _feed(classifier, 1_000.0, 3.0, _still)
    _feed(classifier, 1_003.0, 1.0, _oscillate())  # window 1: ACTIVE
    assert classifier.state is MovementState.BRIEF_MOVEMENT
    assert classifier.state is not MovementState.SUSTAINED_ACTIVITY
    _feed(classifier, 1_004.0, 1.0, _oscillate())  # window 2: ACTIVE
    assert classifier.state is MovementState.SUSTAINED_ACTIVITY


def test_hysteresis_holds_sustained_until_release_windows():
    classifier = MovementClassifier(config=FAST)
    _feed(classifier, 1_000.0, 2.0, _oscillate())  # confirmed SUSTAINED
    assert classifier.state is MovementState.SUSTAINED_ACTIVITY
    _feed(classifier, 1_002.0, 1.0, _still)  # LOW run = 1 < release (2)
    assert classifier.state is MovementState.SUSTAINED_ACTIVITY
    _feed(classifier, 1_003.0, 1.0, _still)  # LOW run = 2 -> release
    assert classifier.state is MovementState.LOW_MOVEMENT


def test_confirm_windows_is_configurable():
    classifier = MovementClassifier(config=dict(FAST, confirm_windows=3))
    _feed(classifier, 1_000.0, 2.0, _oscillate())
    assert classifier.state is MovementState.BRIEF_MOVEMENT
    _feed(classifier, 1_002.0, 1.0, _oscillate())
    assert classifier.state is MovementState.SUSTAINED_ACTIVITY


# ── threshold boundaries (exact, via the pure window decision) ───────


def test_intensity_boundary_is_inclusive():
    classifier = MovementClassifier(config=FAST)
    # dyn_mean exactly at intensity_threshold (0.6): counts (>=).
    level, mean, _, fraction, _ = classifier._classify([0.6] * 50, [])
    assert mean == pytest.approx(0.6)
    assert fraction == 1.0
    assert level is WindowLevel.ACTIVE
    # One tick below: does not.
    level, *_ = classifier._classify([0.59] * 50, [])
    assert level is WindowLevel.LOW


def test_fraction_boundary_is_inclusive():
    classifier = MovementClassifier(config=FAST)
    # Mean well above intensity, active fraction exactly 0.30: ACTIVE.
    values = [6.0] * 30 + [0.0] * 70
    level, mean, _, fraction, _ = classifier._classify(values, [])
    assert fraction == pytest.approx(0.30)
    assert mean >= 0.6
    assert level is WindowLevel.ACTIVE
    # 0.29: a few large spikes are not sustained movement.
    level, *_ = classifier._classify([6.0] * 29 + [0.0] * 71, [])
    assert level is WindowLevel.LOW


def test_gyro_evidence_classifies_active_window():
    classifier = MovementClassifier(config=FAST)
    # Quiet accelerometer, continuous rotation above gyro_active_threshold.
    level, _, _, _, gyro_fraction = classifier._classify(
        [0.0] * 50, [1.0] * 50
    )
    assert gyro_fraction == 1.0
    assert level is WindowLevel.ACTIVE
    # No gyro data at all: accel-only decision, not UNKNOWN/ACTIVE.
    level, _, _, _, gyro_fraction = classifier._classify([0.0] * 50, [])
    assert gyro_fraction is None
    assert level is WindowLevel.LOW


def test_sample_active_threshold_boundary_counts_at_threshold():
    classifier = MovementClassifier(config=FAST)
    # Samples exactly at sample_active_threshold (0.5) count as active.
    _, _, _, fraction, _ = classifier._classify([0.5] * 30 + [0.49] * 70, [])
    assert fraction == pytest.approx(0.30)


# ── missing / invalid / stale data ───────────────────────────────────


def test_missing_motion_fields_are_rejected_not_treated_as_still():
    classifier = MovementClassifier(config=FAST)
    missing = SimpleNamespace(
        ax=None, ay=None, az=None, gx=None, gy=None, gz=None,
        accel_magnitude=None,
    )
    assert classifier.feed(missing, now=1_000.0) is False
    assert classifier.invalid_samples == 1
    assert classifier.summary(now=1_000.0)["data_status"] is DataStatus.MISSING


def test_non_finite_motion_values_are_rejected():
    classifier = MovementClassifier(config=FAST)
    nan = _reading(float("nan"))
    nan.ax = float("nan")
    inf = _reading(float("inf"), mag=float("inf"))
    assert classifier.feed(nan, now=1_000.0) is False
    assert classifier.feed(inf, now=1_000.1) is False
    assert classifier.invalid_samples == 2


def test_sparse_window_is_unknown_not_movement_or_stillness():
    classifier = MovementClassifier(config=FAST)
    # 5 samples over 1.2 s: below min_samples and min_coverage.
    _slow_feed(classifier, 1_000.0, 1.2, _still, dt=0.24)
    summary = classifier.summary(now=1_001.5)
    assert summary["last_window"].level is WindowLevel.UNKNOWN
    assert summary["state"] is MovementState.UNKNOWN


def test_data_status_becomes_stale_after_silence():
    classifier = MovementClassifier(config=FAST)
    _feed(classifier, 1_000.0, 2.0, _still)
    assert classifier.data_status(now=1_003.0) is DataStatus.OK
    assert classifier.data_status(now=1_010.0) is DataStatus.STALE
    assert classifier.summary(now=1_010.0)["data_status"] is DataStatus.STALE


def test_gap_resets_runs_and_recovers_after_resume():
    classifier = MovementClassifier(config=FAST)
    _feed(classifier, 1_000.0, 1.0, _oscillate())  # ACTIVE -> BRIEF
    assert classifier.state is MovementState.BRIEF_MOVEMENT
    # Long outage: in-progress evidence is invalidated on resume.
    _feed(classifier, 1_020.0, 0.5, _still)  # gap of 19 s > stale_after
    assert classifier.state is MovementState.UNKNOWN
    assert classifier.summary(now=1_020.5)["active_run"] == 0
    # Recovery: fresh windows classify from scratch.
    _feed(classifier, 1_020.5, 2.0, _still)
    assert classifier.state is MovementState.LOW_MOVEMENT
    _feed(classifier, 1_022.5, 2.0, _oscillate())
    assert classifier.state is MovementState.SUSTAINED_ACTIVITY


def test_reset_clears_all_state():
    classifier = MovementClassifier(config=FAST)
    _feed(classifier, 1_000.0, 2.0, _oscillate())
    classifier.reset()
    summary = classifier.summary(now=1_002.0)
    assert summary["state"] is MovementState.UNKNOWN
    assert summary["data_status"] is DataStatus.MISSING
    assert summary["last_window"] is None
    assert summary["invalid_samples"] == 0


# ── motion-artifact alignment (PPG/GSR must not become "stress") ─────


def test_walking_windows_flag_motion_artifacts_without_stress_score():
    from app.processing.features import compute_window_features
    from app.response.analysis import FLAG_MOVEMENT, analyze_physiological
    from app.sensors.simulated import simulate_raw_readings

    readings = simulate_raw_readings(
        "walking", duration_seconds=20.0, sampling_rate_hz=RATE, seed=3
    )
    window = compute_window_features(readings, window_index=0)
    # Walking contaminates PPG/GSR windows -> the existing artifact path.
    assert window.quality.movement_contaminated is True
    # Movement alone never yields a physiological/stress score.
    response = analyze_physiological(window, window)
    assert FLAG_MOVEMENT in response.flags
    assert response.reliable is False
    assert response.score is None


def test_typing_windows_are_not_motion_artifacts():
    from app.processing.features import compute_window_features
    from app.sensors.simulated import simulate_raw_readings

    readings = simulate_raw_readings(
        "typing", duration_seconds=20.0, sampling_rate_hz=RATE, seed=3
    )
    window = compute_window_features(readings, window_index=0)
    # Brief hand movement does not make the PPG/GSR windows unusable.
    assert window.quality.movement_contaminated is False
