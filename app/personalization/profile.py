"""Per-student personalization profile (Phase B).

Maintains a history of activity outcomes for one anonymous student and
turns it into adjusted activity scores.  Design rules:

    - Subjective feedback and reliable physiological response are tracked
      as separate signals and combined with explicit weights.
    - A single session never dominates: observed means are shrunk toward a
      neutral prior using ``prior_weight`` pseudo-observations.
    - Missing feedback or an unreliable sensor window simply does not count
      toward the relevant signal (it is not treated as a zero).
    - Until ``min_observations`` outcomes exist for an activity/need pair,
      no personalization is applied (``personalized_score`` returns None)
      and the rule-based recommendation stands on its own.

The profile is pure data + arithmetic; persistence lives in
app.database.  See docs/RECOMMENDATION_ENGINE.md and docs/DATA_MODEL.md.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Iterable, Optional, Tuple

from app.config import PERSONALIZATION


def _clip(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


@dataclass(frozen=True)
class ActivityOutcome:
    """One completed (or attempted) activity session's outcomes."""

    activity_id: str
    need: str
    completed: bool = False
    duration_seconds: Optional[int] = None
    subjective_score: Optional[float] = None
    physiological_score: Optional[float] = None
    physiological_reliable: bool = False
    session_id: str = ""

    def counted_subjective(self) -> bool:
        return self.subjective_score is not None

    def counted_physiological(self) -> bool:
        return self.physiological_score is not None and self.physiological_reliable


@dataclass
class ActivityStats:
    """Accumulated outcomes for one (activity, need) pair."""

    activity_id: str
    need: str
    n_sessions: int = 0
    n_completed: int = 0
    n_subjective: int = 0
    n_physiological: int = 0
    _subjective_sum: float = 0.0
    _physiological_sum: float = 0.0

    @property
    def subjective_mean(self) -> Optional[float]:
        if self.n_subjective == 0:
            return None
        return self._subjective_sum / self.n_subjective

    @property
    def physiological_mean(self) -> Optional[float]:
        if self.n_physiological == 0:
            return None
        return self._physiological_sum / self.n_physiological

    @property
    def completion_rate(self) -> Optional[float]:
        if self.n_sessions == 0:
            return None
        return self.n_completed / self.n_sessions

    @property
    def n_observations(self) -> int:
        return self.n_subjective + self.n_physiological

    def to_dict(self) -> dict:
        return {
            "activity_id": self.activity_id,
            "need": self.need,
            "n_sessions": self.n_sessions,
            "n_completed": self.n_completed,
            "n_subjective": self.n_subjective,
            "n_physiological": self.n_physiological,
            "subjective_mean": self.subjective_mean,
            "physiological_mean": self.physiological_mean,
            "completion_rate": self.completion_rate,
        }


class PersonalizationProfile:
    """Outcome history and adjusted scores for one student."""

    def __init__(
        self,
        student_id: str,
        *,
        config: Optional[Dict] = None,
        outcomes: Optional[Iterable[ActivityOutcome]] = None,
    ) -> None:
        self.student_id = student_id
        self.config = dict(PERSONALIZATION)
        if config:
            self.config.update(config)
        self._stats: Dict[Tuple[str, str], ActivityStats] = {}
        for outcome in outcomes or ():
            self.record(outcome)

    # ── recording ────────────────────────────────────────────────────

    def record(self, outcome: ActivityOutcome) -> ActivityStats:
        """Add one outcome and return the updated stats for its pair."""
        key = (outcome.activity_id, outcome.need)
        stats = self._stats.get(key)
        if stats is None:
            stats = ActivityStats(activity_id=outcome.activity_id, need=outcome.need)
            self._stats[key] = stats

        stats.n_sessions += 1
        if outcome.completed:
            stats.n_completed += 1
        if outcome.counted_subjective():
            stats.n_subjective += 1
            stats._subjective_sum += _clip(float(outcome.subjective_score))
        if outcome.counted_physiological():
            stats.n_physiological += 1
            stats._physiological_sum += _clip(float(outcome.physiological_score))
        return stats

    # ── lookup ───────────────────────────────────────────────────────

    def stats_for(self, activity_id: str, need: str) -> ActivityStats:
        stats = self._stats.get((activity_id, need))
        if stats is None:
            return ActivityStats(activity_id=activity_id, need=need)
        return stats

    def personalized_score(self, activity_id: str, need: str) -> Optional[float]:
        """Shrunk expected-helpfulness score, or None if not enough history.

        The result is in [0, 1]; higher means the student has generally
        reported a more helpful response for this activity/need.  Returns
        None until ``min_observations`` outcomes exist, so Phase A rules
        are untouched early on.
        """
        stats = self.stats_for(activity_id, need)
        if stats.n_observations < int(self.config["min_observations"]):
            return None

        components = []
        weights = []
        subj_mean = stats.subjective_mean
        if subj_mean is not None:
            components.append(subj_mean)
            weights.append(float(self.config["subjective_weight"]))
        phys_mean = stats.physiological_mean
        if phys_mean is not None:
            components.append(phys_mean)
            weights.append(float(self.config["physiological_weight"]))
        if not components:
            return None

        observed = sum(c * w for c, w in zip(components, weights)) / sum(weights)
        prior = float(self.config["prior_score"])
        k = float(self.config["prior_weight"])
        n = stats.n_observations
        return _clip((n * observed + k * prior) / (n + k))

    # ── reporting ────────────────────────────────────────────────────

    def summary(self) -> dict:
        return {
            "student_id": self.student_id,
            "profile_version": self.config["profile_version"],
            "activities": [s.to_dict() for s in self._stats.values()],
        }
