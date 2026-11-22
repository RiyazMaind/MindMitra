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

Phase C (Model 2, ``app.advisor``) plugs in through an optional
``model2`` helpfulness predictor plus an optional ``history``
(:class:`app.advisor.OutcomeHistory`).  When the request carries a
Model 1 sensor-pattern *state* that is known, at or above the
confidence floor, and the predictor is present, each candidate's score
is blended with the predicted helpfulness for this student in this
state — capped by ``MODEL2["blend_weight"]``.  The state is context
only: candidates are still filtered by the student-selected need and
available time first, and without a state (or artifact) behaviour is
exactly Phase A/B.  See docs/RECOMMENDATION_ENGINE.md.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Mapping, Optional, Sequence, Tuple

from app.activities import Activity, ActivityCatalog, default_catalog
from app.config import MODEL2, RECOMMENDATION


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
    # Model 1 sensor-pattern category for the current window, when a
    # state estimator produced one.  Context only, never a diagnosis.
    state: Optional[str] = None
    state_confidence: Optional[float] = None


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
    state: Optional[str] = None
    state_confidence: Optional[float] = None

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
            "state": self.state,
            "state_confidence": self.state_confidence,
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
        model2=None,
        history=None,
    ) -> None:
        self.catalog = catalog if catalog is not None else default_catalog()
        self.config = dict(RECOMMENDATION)
        if config:
            self.config.update(config)
        self.profile = profile
        self.model2 = model2
        self.history = history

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

        state = self._effective_state(request)

        personalized = False
        if self.profile is not None:
            personalized = any(
                self.profile.personalized_score(a.activity_id, request.need)
                is not None
                for a in candidates
            )

        scored = [self._score(activity, request, state) for activity in candidates]
        scored.sort(key=lambda s: (-s.score, s.activity_id))

        # Only claim the Model 2 method (and record the state context)
        # when at least one candidate was actually re-ranked with it.
        blended = any("helpfulness_fit" in s.breakdown for s in scored)
        used_state = state if blended else None

        if blended:
            method = MODEL2["engine_version"]
        elif personalized:
            method = self.config["personalized_engine_version"]
        else:
            method = self.config["engine_version"]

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
                state=used_state,
                state_confidence=(
                    request.state_confidence if used_state is not None else None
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
            state=used_state,
            state_confidence=(
                request.state_confidence if used_state is not None else None
            ),
        )

    # ── scoring ──────────────────────────────────────────────────────

    def _model2_allowed(self, state: Optional[str]) -> bool:
        """Blend Model 2 only after this student has their own feedback.

        A new student has no outcomes yet. The synthetic predictor must
        not replace the catalogue's first suggestion for them.
        """
        if state is None or self.model2 is None:
            return False
        if self.history is None:
            return True
        return bool(getattr(self.history, "has_feedback", False))

    def _effective_state(self, request: RecommendationRequest) -> Optional[str]:
        """The state to use as context, or None for Phase A/B behaviour."""
        state = request.state
        if state is None or state not in MODEL2["state_labels"]:
            return None
        confidence = request.state_confidence
        if confidence is not None and confidence < float(
            MODEL2["min_state_confidence"]
        ):
            return None  # the estimator itself is unsure: ignore the state
        return state

    def _score(
        self, activity: Activity, request: RecommendationRequest,
        state: Optional[str] = None,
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
        base_score = sum(components[k] * weights[k] for k in components) / total_weight

        score = _clip(base_score)
        if self._model2_allowed(state):
            helpfulness = self._helpfulness_fit(activity, request, state)
            if helpfulness is not None:
                blend = float(MODEL2["blend_weight"])
                score = _clip((1.0 - blend) * base_score + blend * helpfulness)
                components["helpfulness_fit"] = helpfulness

        breakdown = MappingProxyType(dict(components))
        reason = self._reason(
            activity, duration, request.need, components, has_history,
            state=state if (state is not None and "helpfulness_fit" in components)
            else None,
        )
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
        if not activity.suits_need(need):
            return 0.0
        # A ranked catalogue names the activity to try first. Other
        # matches stay available, but they do not tie with that first pick.
        if need in activity.best_for:
            return 1.0
        if activity.ranked:
            return 0.65
        return 1.0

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

    def _helpfulness_fit(
        self, activity: Activity, request: RecommendationRequest, state: str
    ) -> Optional[float]:
        """Model 2's predicted helpfulness for this student in this state."""
        if self.model2 is None:
            return None
        from app.advisor import AdvisorContext, build_feature_row

        history_lookup = self.history.lookup if self.history is not None else None
        try:
            row = build_feature_row(
                AdvisorContext(
                    state=state,
                    need=request.need,
                    available_time_seconds=request.available_time_seconds,
                ),
                activity_id=activity.activity_id,
                history_lookup=history_lookup,
            )
        except ValueError:
            # Activity unknown to the Model 2 schema (e.g. a custom
            # catalogue): keep Phase A/B scoring for this candidate.
            return None
        return _clip(float(self.model2.predict(row)))

    @staticmethod
    def _reason(
        activity: Activity,
        duration: int,
        need: str,
        components: Mapping[str, float],
        has_history: bool = False,
        state: Optional[str] = None,
    ) -> str:
        parts = [f"Suited to your selected need '{need}'"]
        parts.append(f"about {max(1, duration // 60)} min" if duration >= 60
                     else f"about {duration}s")
        if components.get("preference_fit", 0.0) > 0:
            parts.append("matches your preferences")
        if has_history:
            parts.append("supported by your past sessions")
        if state is not None:
            parts.append(
                f"recent sensor pattern '{state}' used as context with your "
                "past sessions"
            )
        return "; ".join(parts) + "."


def recommend(request: RecommendationRequest, **kwargs) -> Recommendation:
    """Convenience wrapper around :meth:`RecommendationEngine.recommend`."""
    return RecommendationEngine(**kwargs).recommend(request)
