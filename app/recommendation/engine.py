"""Rule-based activity recommendation (Phase A).

The student explicitly selects what they need help with; MindMitra never
infers a need or a stress level from physiology.  This engine selects an
activity from the catalogue using:

    - the student-selected need,
    - available time,
    - activity suitability and duration fit,
    - student preferences / accessibility requirements,
    - existing activity history, when available.

Phase B personalization (``app.personalization``) plugs in through an
optional ``profile`` whose ``personalized_score`` method contributes a
history term.  Weights and an engine version are recorded so every
recommendation is explainable and reproducible.

See docs/RECOMMENDATION_ENGINE.md.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Mapping, Optional, Sequence, Tuple

from app.activities import Activity, ActivityCatalog, default_catalog
from app.config import RECOMMENDATION


@dataclass(frozen=True)
class RecommendationRequest:
    """Inputs to a recommendation, all supplied by the student or context."""

    student_id: str
    need: str
    available_time_seconds: Optional[int] = None
    context: Mapping[str, Any] = field(default_factory=dict)
    preferences: Sequence[str] = ()
    excluded_activity_ids: Sequence[str] = ()
    quality_status: str = "unknown"


@dataclass(frozen=True)
class ScoredActivity:
    """One candidate activity with its score and explanation."""

    activity_id: str
    name: str
    category: str
    duration_seconds: int
    score: float
    reason: str
    breakdown: Mapping[str, float]

    def to_dict(self) -> dict:
        return {
            "activity_id": self.activity_id,
            "name": self.name,
            "category": self.category,
            "duration_seconds": self.duration_seconds,
            "score": round(self.score, 6),
            "reason": self.reason,
            "breakdown": {k: round(v, 6) for k, v in self.breakdown.items()},
        }


@dataclass(frozen=True)
class Recommendation:
    """The chosen activity plus runner-up alternatives."""

    student_id: str
    need: str
    available_time_seconds: Optional[int]
    method: str
    quality_status: str
    recommended: Optional[ScoredActivity]
    alternatives: Tuple[ScoredActivity, ...] = ()
    reason: str = ""

    def to_dict(self) -> dict:
        return {
            "student_id": self.student_id,
            "need": self.need,
            "available_time_seconds": self.available_time_seconds,
            "method": self.method,
            "quality_status": self.quality_status,
            "recommended": self.recommended.to_dict() if self.recommended else None,
            "alternatives": [a.to_dict() for a in self.alternatives],
            "reason": self.reason,
        }


def _clip(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


class RecommendationEngine:
    """Deterministic, rule-based activity recommender."""

    def __init__(
        self,
        catalog: Optional[ActivityCatalog] = None,
        *,
        config: Optional[Mapping[str, Any]] = None,
        profile=None,
    ) -> None:
        self.catalog = catalog if catalog is not None else default_catalog()
        self.config = dict(RECOMMENDATION)
        if config:
            self.config.update(config)
        self.profile = profile

    # ── public API ───────────────────────────────────────────────────

    def recommend(self, request: RecommendationRequest) -> Recommendation:
        wanted_need = request.need
        candidates = self.catalog.for_need(
            wanted_need,
            available_time_seconds=request.available_time_seconds,
            exclude=request.excluded_activity_ids,
        )
        fallback_used = False
        if not candidates:
            # No activity matches this need/time.  Offer a neutral break
            # rather than inventing a physiological reason.
            candidates = self.catalog.for_need(
                "break",
                available_time_seconds=request.available_time_seconds,
                exclude=request.excluded_activity_ids,
            )
            fallback_used = bool(candidates)

        personalized = False
        if self.profile is not None:
            personalized = any(
                self.profile.personalized_score(a.activity_id, request.need)
                is not None
                for a in candidates
            )

        scored = [self._score(activity, request) for activity in candidates]
        scored.sort(key=lambda s: (-s.score, s.activity_id))

        method = (
            self.config["personalized_engine_version"]
            if personalized
            else self.config["engine_version"]
        )

        if not scored:
            return Recommendation(
                student_id=request.student_id,
                need=wanted_need,
                available_time_seconds=request.available_time_seconds,
                method=method,
                quality_status=request.quality_status,
                recommended=None,
                reason=(
                    "No activity fits the selected need and available time; "
                    "suggest the student choose a short break."
                ),
            )

        recommended = scored[0]
        alternatives = tuple(
            scored[1 : 1 + int(self.config.get("max_alternatives", 3))]
        )
        reason = recommended.reason
        if fallback_used:
            reason = (
                "No activity matched the selected need exactly; offering a "
                "neutral break. " + reason
            )
        if request.quality_status not in ("good", "unknown", "ok", ""):
            reason += (
                " Sensor quality was limited; this suggestion is based on your "
                "selected need, not on sensor readings."
            )

        return Recommendation(
            student_id=request.student_id,
            need=wanted_need,
            available_time_seconds=request.available_time_seconds,
            method=method,
            quality_status=request.quality_status,
            recommended=recommended,
            alternatives=alternatives,
            reason=reason,
        )

    # ── scoring ──────────────────────────────────────────────────────

    def _score(
        self, activity: Activity, request: RecommendationRequest
    ) -> ScoredActivity:
        cfg = self.config
        duration = activity.suggested_duration(request.available_time_seconds)

        components = {
            "need_fit": self._need_fit(activity, request.need),
            "time_fit": self._time_fit(activity, request.available_time_seconds),
            "preference_fit": self._preference_fit(activity, request.preferences),
        }
        weights = {
            "need_fit": cfg.get("weight_need_fit", 1.0),
            "time_fit": cfg.get("weight_time_fit", 0.5),
            "preference_fit": cfg.get("weight_preference_fit", 0.4),
        }

        has_history = False
        history_score = self._history_fit(activity, request)
        if self.profile is not None:
            # Keep the history term for every candidate so scores stay
            # comparable; fall back to the neutral prior when this
            # activity has no history yet.
            has_history = history_score is not None
            if history_score is None:
                history_score = float(cfg.get("history_prior_score", 0.5))
            components["history_fit"] = history_score
            weights["history_fit"] = cfg.get("weight_history", 0.6)

        total_weight = sum(weights.values()) or 1.0
        score = sum(components[k] * weights[k] for k in components) / total_weight

        breakdown = MappingProxyType(dict(components))
        reason = self._reason(activity, duration, request.need, components, has_history)
        return ScoredActivity(
            activity_id=activity.activity_id,
            name=activity.name,
            category=activity.category,
            duration_seconds=duration,
            score=_clip(score),
            reason=reason,
            breakdown=breakdown,
        )

    @staticmethod
    def _need_fit(activity: Activity, need: str) -> float:
        return 1.0 if activity.suits_need(need) else 0.0

    @staticmethod
    def _time_fit(activity: Activity, available_time_seconds: Optional[int]) -> float:
        if available_time_seconds is None:
            return 1.0
        if available_time_seconds >= activity.default_duration_seconds:
            return 1.0
        if activity.default_duration_seconds <= 0:
            return 0.0
        return _clip(available_time_seconds / activity.default_duration_seconds)

    @staticmethod
    def _preference_fit(activity: Activity, preferences: Sequence[str]) -> float:
        prefs = set(preferences)
        if not prefs:
            return 0.0
        if activity.activity_id in prefs:
            return 1.0
        if activity.category in prefs:
            return 0.8
        return 0.0

    def _history_fit(
        self, activity: Activity, request: RecommendationRequest
    ) -> Optional[float]:
        if self.profile is None:
            return None
        score = self.profile.personalized_score(activity.activity_id, request.need)
        return None if score is None else _clip(score)

    @staticmethod
    def _reason(
        activity: Activity,
        duration: int,
        need: str,
        components: Mapping[str, float],
        has_history: bool = False,
    ) -> str:
        parts = [f"Suited to your selected need '{need}'"]
        parts.append(f"about {max(1, duration // 60)} min" if duration >= 60
                     else f"about {duration}s")
        if components.get("preference_fit", 0.0) > 0:
            parts.append("matches your preferences")
        if has_history:
            parts.append("supported by your past sessions")
        return "; ".join(parts) + "."


def recommend(request: RecommendationRequest, **kwargs) -> Recommendation:
    """Convenience wrapper around :meth:`RecommendationEngine.recommend`."""
    return RecommendationEngine(**kwargs).recommend(request)
