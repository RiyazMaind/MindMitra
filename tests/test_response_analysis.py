"""Tests for pre/post response analysis (subjective vs physiological)."""

import math
from datetime import datetime, timezone

import pytest

from app.processing.features import compute_window_features
from app.response import SubjectiveFeedback, analyze_response
from app.response.analysis import (
    FLAG_HEURISTIC_DIRECTION,
    FLAG_MOVEMENT,
    FLAG_NOT_COMPARABLE,
    FLAG_NO_PHYSIOLOGICAL,
    analyze_physiological,
)
from app.sensors.parser import RawReading

_EPOCH = datetime(2026, 1, 1, tzinfo=timezone.utc)


def make_reading(time_ms, *, bpm=80.0, gsr_adc=600, ax=0.0, ay=0.0, az=9.81):
    return RawReading(
        time_ms=time_ms,
        ir=118000,
        bpm=bpm,
        gsr_adc=gsr_adc,
        ax=ax,
        ay=ay,
        az=az,
        gx=0.0,
        gy=0.0,
        gz=0.0,
        accel_magnitude=math.sqrt(ax * ax + ay * ay + az * az),
        received_at_utc=_EPOCH,
        session_id="s",
    )


def window(*, bpm=80.0, gsr_adc=600, az=9.81, n=5, baseline_adc=600.0, start=1000):
    readings = [
        make_reading(start + i * 20, bpm=bpm, gsr_adc=gsr_adc, az=az)
        for i in range(n)
    ]
    return compute_window_features(readings, window_index=0, baseline_adc=baseline_adc)


def moving_window(*, n=6):
    readings = [
        make_reading(1000 + i * 20, az=13.0 if i % 2 == 0 else 6.0) for i in range(n)
    ]
    return compute_window_features(readings, window_index=0, baseline_adc=600.0)


# ── subjective feedback ──────────────────────────────────────────────


def test_subjective_no_feedback_is_none():
    assert SubjectiveFeedback().score() is None


def test_subjective_helped_maps_to_one_and_zero():
    assert SubjectiveFeedback(helped=True).score() == 1.0
    assert SubjectiveFeedback(helped=False).score() == 0.0


def test_subjective_rating_is_clipped():
    assert SubjectiveFeedback(rating=0.5).score() == pytest.approx(0.5)
    assert SubjectiveFeedback(rating=2.0).score() == 1.0
    assert SubjectiveFeedback(rating=-1.0).score() == 0.0


def test_subjective_helped_and_rating_average():
    assert SubjectiveFeedback(helped=True, rating=0.0).score() == pytest.approx(0.5)


# ── physiological response ───────────────────────────────────────────


def test_physiological_deltas_and_heuristic_score():
    pre = window(bpm=80.0, gsr_adc=600)
    post = window(bpm=70.0, gsr_adc=540, start=5000)
    phys = analyze_physiological(pre, post)
    assert phys.hr_median_delta == pytest.approx(-10.0)
    assert phys.gsr_relative_change_delta == pytest.approx(-0.1)
    assert phys.gsr_median_delta_adc == pytest.approx(-60.0)
    assert phys.reliable is True
    assert phys.score == pytest.approx(0.75)
    assert FLAG_HEURISTIC_DIRECTION in phys.flags


def test_movement_contamination_makes_response_unreliable():
    phys = analyze_physiological(moving_window(), moving_window())
    assert phys.reliable is False
    assert phys.score is None
    assert FLAG_MOVEMENT in phys.flags
    assert FLAG_NO_PHYSIOLOGICAL in phys.flags


def test_missing_window_is_not_comparable():
    phys = analyze_physiological(None, window())
    assert phys.reliable is False
    assert phys.score is None
    assert FLAG_NOT_COMPARABLE in phys.flags


def test_small_window_below_min_samples_is_not_comparable():
    tiny = window(n=1)
    phys = analyze_physiological(tiny, tiny, min_samples=3)
    assert phys.reliable is False
    assert FLAG_NOT_COMPARABLE in phys.flags


# ── full analysis ────────────────────────────────────────────────────


def test_analysis_separates_subjective_and_physiological():
    analysis = analyze_response(
        activity_id="box_breathing",
        need="relaxation",
        pre_window=window(bpm=80.0, gsr_adc=600),
        post_window=window(bpm=70.0, gsr_adc=540, start=5000),
        feedback=SubjectiveFeedback(helped=True, rating=0.8),
        completed=True,
        duration_seconds=180,
    )
    data = analysis.to_dict()
    assert data["subjective"]["subjective_score"] == pytest.approx(0.9)
    assert data["physiological_score"] == pytest.approx(0.75)
    assert data["physiological_reliable"] is True
    assert analysis.subjective_score == pytest.approx(0.9)
    assert analysis.physiological_score == pytest.approx(0.75)


def test_analysis_without_feedback_has_none_subjective_score():
    analysis = analyze_response(
        activity_id="box_breathing",
        need="relaxation",
        pre_window=window(),
        post_window=window(start=5000),
    )
    assert analysis.subjective_score is None
    assert analysis.to_dict()["subjective"]["helped"] is None


def test_windows_are_not_mutated_by_analysis():
    pre = window()
    post = window(start=5000)
    before = (pre.to_dict(), post.to_dict())
    analyze_response(
        activity_id="x", need="relaxation", pre_window=pre, post_window=post
    )
    assert (pre.to_dict(), post.to_dict()) == before
