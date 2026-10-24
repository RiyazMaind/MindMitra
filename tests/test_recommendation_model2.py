"""Tests for Model 2 integration into the recommendation engine.

Policy under test (docs/RECOMMENDATION_ENGINE.md):

    - The student-selected need stays primary: Model 2 only re-ranks
      candidates that already pass the need/time filters.
    - The Model 1 state is a *context* signal: with no state, an
      unknown label, a low-confidence prediction, or a missing
      artifact, behaviour is exactly Phase A/B.
    - Every Model 2 recommendation records the method version and the
      state context used, and remains deterministic and in [0, 1].
"""

import pytest

from app.activities import ActivityCatalog
from app.config import MODEL2
from app.recommendation import RecommendationEngine, RecommendationRequest

# Real catalogue ids (the Model 2 schema is keyed by the app catalogue).
SLOWER = "body_scan"      # sorts first alphabetically: wins rule-only ties
FASTER = "box_breathing"


def make_catalog():
    return ActivityCatalog.from_dicts(
        [
            {
                "id": FASTER,
                "name": "Box breathing",
                "category": "breathing",
                "needs": ["relaxation", "break"],
                "default_duration_seconds": 180,
                "min_duration_seconds": 60,
                "max_duration_seconds": 300,
            },
            {
                "id": SLOWER,
                "name": "Short body scan",
                "category": "meditation",
                "needs": ["relaxation"],
                "default_duration_seconds": 240,
                "min_duration_seconds": 60,
                "max_duration_seconds": 300,
            },
        ]
    )


class ColumnRegressor:
    """Test predictor that returns a fixed helpfulness per activity."""

    def __init__(self, scores):
        self.scores = scores  # activity_id -> helpfulness in [0, 1]

    def predict(self, feature_row):
        for activity_id, value in self.scores.items():
            if feature_row.get(f"activity__{activity_id}") == 1.0:
                return value
        return 0.5


def engine_with_model2(scores, **kwargs):
    return RecommendationEngine(make_catalog(), model2=ColumnRegressor(scores),
                                **kwargs)


def request(**overrides):
    base = dict(student_id="s-1", need="relaxation",
                available_time_seconds=300, state="MEDIUM",
                state_confidence=0.9)
    base.update(overrides)
    return RecommendationRequest(**base)


# ── blending ────────────────────────────────────────────────────────


def test_model2_helpfulness_can_change_the_ranking():
    # Rules alone tie on fitness; deterministic id order picks body_scan.
    plain = RecommendationEngine(make_catalog()).recommend(request(state=None))
    assert plain.recommended.activity_id == SLOWER

    # Model 2 knows this student reports box breathing helps in MEDIUM moments.
    engine = engine_with_model2({SLOWER: 0.2, FASTER: 0.95})
    result = engine.recommend(request())
    assert result.recommended.activity_id == FASTER
    assert result.method == MODEL2["engine_version"]
    assert result.recommended.breakdown["helpfulness_fit"] == pytest.approx(0.95)
    assert result.recommended.breakdown["need_fit"] == 1.0


def test_model2_reweighting_is_capped_by_blend_weight():
    engine = engine_with_model2({SLOWER: 0.0, FASTER: 1.0})
    result = engine.recommend(request())
    # FASTER wins, but its final score must be the capped blend, not 1.0
    assert result.recommended.activity_id == FASTER
    assert result.recommended.score < 1.0
    assert result.recommended.score > 0.5  # rules score was high anyway


def test_never_recommends_an_excluded_activity_even_if_most_helpful():
    # Model 2 only re-ranks candidates that pass the pre-filters; it can
    # never smuggle back an activity the student excluded.
    engine = engine_with_model2({SLOWER: 1.0, FASTER: 1.0})
    result = engine.recommend(
        request(excluded_activity_ids=[SLOWER, FASTER])
    )
    assert result.recommended is None


def test_scores_stay_in_unit_interval():
    engine = engine_with_model2({SLOWER: 1.0, FASTER: 1.0})
    result = engine.recommend(request())
    for scored in (result.recommended, *result.alternatives):
        assert 0.0 <= scored.score <= 1.0


# ── fallbacks: Phase A/B behaviour must be untouched ────────────────


def test_without_state_engine_behaves_like_phase_b():
    engine = engine_with_model2({SLOWER: 0.0, FASTER: 0.99})
    result = engine.recommend(request(state=None))
    assert "helpfulness_fit" not in result.recommended.breakdown
    assert result.method != MODEL2["engine_version"]


def test_unknown_state_label_is_ignored():
    engine = engine_with_model2({SLOWER: 0.0, FASTER: 0.99})
    result = engine.recommend(request(state="VERY_STRESSED"))
    assert result.method != MODEL2["engine_version"]
    assert "helpfulness_fit" not in result.recommended.breakdown


def test_low_confidence_state_is_ignored():
    floor = float(MODEL2["min_state_confidence"])
    engine = engine_with_model2({SLOWER: 0.0, FASTER: 0.99})
    result = engine.recommend(request(state_confidence=floor - 0.1))
    assert result.method != MODEL2["engine_version"]


def test_missing_model2_artifact_is_not_an_error():
    engine = RecommendationEngine(make_catalog())  # model2=None
    result = engine.recommend(request())  # state present, but no predictor
    assert result.recommended is not None
    assert result.method != MODEL2["engine_version"]


def test_activity_outside_model2_schema_falls_back_to_rules():
    # A custom catalogue activity that Model 2 has never seen must not
    # crash the engine; it is simply scored by the rules.
    catalog = ActivityCatalog.from_dicts(
        [
            {
                "id": "brand_new_activity",
                "name": "Brand new",
                "category": "break",
                "needs": ["relaxation"],
                "default_duration_seconds": 120,
                "min_duration_seconds": 60,
                "max_duration_seconds": 300,
            },
        ]
    )
    engine = RecommendationEngine(
        catalog, model2=ColumnRegressor({FASTER: 0.99})
    )
    result = engine.recommend(request())
    assert result.recommended.activity_id == "brand_new_activity"
    assert "helpfulness_fit" not in result.recommended.breakdown
    assert result.method != MODEL2["engine_version"]


def test_confidence_at_floor_is_still_used():
    floor = float(MODEL2["min_state_confidence"])
    engine = engine_with_model2({SLOWER: 0.2, FASTER: 0.95})
    result = engine.recommend(request(state_confidence=floor))
    assert result.method == MODEL2["engine_version"]
    assert result.recommended.activity_id == FASTER


# ── explanation and provenance ──────────────────────────────────────


def test_reason_explains_the_state_context():
    engine = engine_with_model2({SLOWER: 0.2, FASTER: 0.9})
    result = engine.recommend(request())
    assert "MEDIUM" in result.reason
    assert "sensor pattern" in result.reason


def test_recommendation_records_state_context():
    engine = engine_with_model2({SLOWER: 0.5, FASTER: 0.5})
    result = engine.recommend(request(state_confidence=0.8))
    assert result.state == "MEDIUM"
    assert result.state_confidence == pytest.approx(0.8)
    as_dict = result.to_dict()
    assert as_dict["state"] == "MEDIUM"
    assert as_dict["method"] == MODEL2["engine_version"]


def test_model2_output_is_deterministic():
    engine = engine_with_model2({SLOWER: 0.71, FASTER: 0.7})
    first = engine.recommend(request())
    second = engine.recommend(request())
    assert first.to_dict() == second.to_dict()
