"""MindMitra - Personalization module.

Phase B: per-student activity-outcome history and shrunk activity scores
that feed back into recommendations (see docs/RECOMMENDATION_ENGINE.md).

    from app.personalization import ActivityOutcome, PersonalizationProfile

    profile = PersonalizationProfile("student-1")
    profile.record(ActivityOutcome("box_breathing", "relaxation",
                                   subjective_score=1.0))
    profile.personalized_score("box_breathing", "relaxation")
"""

from app.personalization.profile import (
    ActivityOutcome,
    ActivityStats,
    PersonalizationProfile,
)

__all__ = ["ActivityOutcome", "ActivityStats", "PersonalizationProfile"]
