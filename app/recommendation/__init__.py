"""MindMitra - Recommendation module.

Phase A: transparent, rule-based activity recommendation driven by the
student-selected need, available time, suitability, preferences, and
existing activity history (see docs/RECOMMENDATION_ENGINE.md).

    from app.recommendation import RecommendationEngine, RecommendationRequest

    engine = RecommendationEngine()
    result = engine.recommend(
        RecommendationRequest(student_id="s-1", need="relaxation",
                              available_time_seconds=180)
    )
"""

from app.recommendation.engine import (
    Recommendation,
    RecommendationEngine,
    RecommendationRequest,
    ScoredActivity,
    recommend,
)

__all__ = [
    "Recommendation",
    "RecommendationEngine",
    "RecommendationRequest",
    "ScoredActivity",
    "recommend",
]
