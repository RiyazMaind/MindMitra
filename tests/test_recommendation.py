"""Tests for the Phase A rule-based recommendation engine."""

import pytest

from app.activities import ActivityCatalog
from app.config import RECOMMENDATION
from app.personalization import ActivityOutcome, PersonalizationProfile
from app.recommendation import RecommendationEngine, RecommendationRequest


def make_catalog():
    return ActivityCatalog.from_dicts(
        [
            {
                "id": "breathing",
                "name": "Breathing",
                "category": "breathing",
                "needs": ["relaxation", "break"],
                "default_duration_seconds": 180,
                "min_duration_seconds": 60,
                "max_duration_seconds": 300,
            },
            {
                "id": "yoga",
                "name": "Yoga",
                "category": "yoga",
                "needs": ["relaxation"],
                "default_duration_seconds": 300,
                "min_duration_seconds": 120,
                "max_duration_seconds": 600,
            },
            {
                "id": "pause",
                "name": "Pause",
                "category": "break",
                "needs": ["break"],
                "default_duration_seconds": 60,
                "min_duration_seconds": 30,
                "max_duration_seconds": 120,
            },
        ]
    )


def test_recommends_activity_for_selected_need():
    engine = RecommendationEngine(make_catalog())
    result = engine.recommend(
        RecommendationRequest(student_id="s-1", need="relaxation",
                              available_time_seconds=300)
    )
    assert result.recommended is not None
    assert result.recommended.activity_id in {"breathing", "yoga"}
    assert result.method == RECOMMENDATION["engine_version"]
    assert "relaxation" in result.reason


def test_respects_available_time():
    engine = RecommendationEngine(make_catalog())
    result = engine.recommend(
        RecommendationRequest(student_id="s-1", need="relaxation",
                              available_time_seconds=90)
    )
    # Yoga needs 120s minimum, so only breathing is eligible.
    assert result.recommended.activity_id == "breathing"


def test_preferences_boost_matching_category():
    engine = RecommendationEngine(make_catalog())
    result = engine.recommend(
        RecommendationRequest(student_id="s-1", need="relaxation",
                              available_time_seconds=600,
                              preferences=["yoga"])
    )
    assert result.recommended.activity_id == "yoga"


def test_excluded_activities_are_not_recommended():
    engine = RecommendationEngine(make_catalog())
    result = engine.recommend(
        RecommendationRequest(student_id="s-1", need="relaxation",
                              available_time_seconds=600,
                              excluded_activity_ids=["yoga"])
    )
    assert result.recommended.activity_id == "breathing"


def test_deterministic_output():
    engine = RecommendationEngine(make_catalog())
    req = RecommendationRequest(student_id="s-1", need="relaxation",
                                available_time_seconds=600)
    first = engine.recommend(req)
    second = engine.recommend(req)
    assert first.to_dict() == second.to_dict()


def test_unknown_need_falls_back_to_neutral_break():
    engine = RecommendationEngine(make_catalog())
    result = engine.recommend(
        RecommendationRequest(student_id="s-1", need="something-else",
                              available_time_seconds=60)
    )
    assert result.recommended is not None
    assert result.recommended.category == "break"
    assert "neutral break" in result.reason


def test_already_used_activity_returns_suggestion_not_crash():
    catalog = ActivityCatalog.from_dicts(
        [
            {
                "id": "only",
                "category": "breathing",
                "needs": ["relaxation"],
                "default_duration_seconds": 60,
            }
        ]
    )
    engine = RecommendationEngine(catalog)
    result = engine.recommend(
        RecommendationRequest(student_id="s-1", need="relaxation",
                              available_time_seconds=600,
                              excluded_activity_ids=["only"])
    )
    assert result.recommended is None
    assert "No activity" in result.reason


def test_profile_history_changes_method_and_score():
    profile = PersonalizationProfile("s-1")
    for _ in range(3):
        profile.record(
            ActivityOutcome("breathing", "relaxation", subjective_score=1.0)
        )
    engine = RecommendationEngine(make_catalog(), profile=profile)
    result = engine.recommend(
        RecommendationRequest(student_id="s-1", need="relaxation",
                              available_time_seconds=300)
    )
    assert result.method == RECOMMENDATION["personalized_engine_version"]
    assert result.recommended.activity_id == "breathing"
    assert "history_fit" in result.recommended.breakdown
    assert result.recommended.breakdown["history_fit"] > RECOMMENDATION["history_prior_score"]


def test_no_stress_thresholds_in_config():
    assert "stress_threshold_low" not in RECOMMENDATION
    assert "stress_threshold_high" not in RECOMMENDATION


def test_low_quality_note_is_added_to_reason():
    engine = RecommendationEngine(make_catalog())
    result = engine.recommend(
        RecommendationRequest(student_id="s-1", need="break",
                              available_time_seconds=60,
                              quality_status="poor")
    )
    assert "sensor readings" in result.reason
