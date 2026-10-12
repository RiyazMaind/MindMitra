"""Tests for Phase B per-student personalization."""

import pytest

from app.personalization import ActivityOutcome, PersonalizationProfile


def test_no_personalization_before_minimum_observations():
    profile = PersonalizationProfile("s-1")
    profile.record(ActivityOutcome("breathing", "relaxation", subjective_score=1.0))
    assert profile.personalized_score("breathing", "relaxation") is None


def test_score_is_shrunk_toward_prior():
    profile = PersonalizationProfile("s-1")
    for _ in range(2):
        profile.record(
            ActivityOutcome("breathing", "relaxation", subjective_score=1.0)
        )
    # (2 * 1.0 + 3 * 0.5) / (2 + 3) = 0.7
    assert profile.personalized_score("breathing", "relaxation") == pytest.approx(0.7)


def test_single_strong_session_does_not_dominate():
    profile = PersonalizationProfile("s-1")
    profile.record(ActivityOutcome("breathing", "relaxation", subjective_score=1.0))
    profile.record(ActivityOutcome("breathing", "relaxation", subjective_score=1.0))
    score = profile.personalized_score("breathing", "relaxation")
    assert score < 1.0
    assert score > 0.5


def test_unreliable_physiological_is_not_counted():
    profile = PersonalizationProfile("s-1")
    for _ in range(3):
        profile.record(
            ActivityOutcome(
                "breathing",
                "relaxation",
                physiological_score=1.0,
                physiological_reliable=False,
            )
        )
    stats = profile.stats_for("breathing", "relaxation")
    assert stats.n_physiological == 0
    assert profile.personalized_score("breathing", "relaxation") is None


def test_missing_feedback_is_not_treated_as_zero():
    profile = PersonalizationProfile("s-1")
    profile.record(ActivityOutcome("breathing", "relaxation", subjective_score=None))
    profile.record(
        ActivityOutcome(
            "breathing",
            "relaxation",
            physiological_score=1.0,
            physiological_reliable=False,
        )
    )
    stats = profile.stats_for("breathing", "relaxation")
    assert stats.n_subjective == 0
    assert stats.n_observations == 0
    assert profile.personalized_score("breathing", "relaxation") is None


def test_subjective_and_physiological_combine():
    profile = PersonalizationProfile("s-1", config={"min_observations": 1})
    profile.record(
        ActivityOutcome(
            "breathing",
            "relaxation",
            subjective_score=1.0,
            physiological_score=0.5,
            physiological_reliable=True,
        )
    )
    stats = profile.stats_for("breathing", "relaxation")
    assert stats.n_subjective == 1
    assert stats.n_physiological == 1
    assert stats.subjective_mean == pytest.approx(1.0)
    assert stats.physiological_mean == pytest.approx(0.5)
    assert profile.personalized_score("breathing", "relaxation") is not None


def test_completion_rate_is_tracked_separately():
    profile = PersonalizationProfile("s-1")
    profile.record(
        ActivityOutcome("breathing", "relaxation", completed=True, subjective_score=1.0)
    )
    profile.record(
        ActivityOutcome("breathing", "relaxation", completed=False, subjective_score=0.0)
    )
    stats = profile.stats_for("breathing", "relaxation")
    assert stats.n_sessions == 2
    assert stats.completion_rate == pytest.approx(0.5)


def test_needs_are_scored_independently():
    profile = PersonalizationProfile("s-1", config={"min_observations": 1})
    profile.record(ActivityOutcome("breathing", "relaxation", subjective_score=1.0))
    profile.record(ActivityOutcome("breathing", "focus", subjective_score=0.0))
    # (1 * observed + 3 * 0.5) / 4
    assert profile.personalized_score("breathing", "relaxation") == pytest.approx(0.625)
    assert profile.personalized_score("breathing", "focus") == pytest.approx(0.375)


def test_summary_reports_version_and_activities():
    profile = PersonalizationProfile("s-1")
    profile.record(ActivityOutcome("breathing", "relaxation", subjective_score=1.0))
    summary = profile.summary()
    assert summary["student_id"] == "s-1"
    assert summary["profile_version"]
    assert summary["activities"][0]["activity_id"] == "breathing"
