"""Shrunk outcome history for the Model 2 advisor.

Answers "what helped this student in moments like this?" for one
(activity, state) or (activity, need) pair, using the same discipline as
Phase B personalization (docs/RECOMMENDATION_ENGINE.md):

    - observed means are shrunk toward a neutral prior with
      ``prior_weight`` pseudo-observations, so a single session cannot
      dominate;
    - sessions without subjective feedback are not counted (missing is
      not zero);
    - state keys and need keys are tracked separately, so the same
      activity can score differently for different moments.

The state stored on a past session is the Model 1 sensor-pattern
category recorded at that time; a session recorded without a state is
counted only under its need key.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterable, Optional, Tuple

from app.config import MODEL2


@dataclass(frozen=True)
class StateOutcome:
    """One past activity session's outcome, with its recorded state."""

    activity_id: str
    need: str
    state: Optional[str] = None
    subjective_score: Optional[float] = None
    completed: bool = False


class _PairStats:
    __slots__ = ("n", "_sum")

    def __init__(self) -> None:
        self.n = 0
        self._sum = 0.0

    def add(self, score: float) -> None:
        self.n += 1
        self._sum += score

    @property
    def mean(self) -> Optional[float]:
        return None if self.n == 0 else self._sum / self.n


class OutcomeHistory:
    """Accumulated, shrunk helpfulness history for one student."""

    def __init__(
        self,
        outcomes: Iterable[StateOutcome] = (),
        *,
        config: Optional[Dict] = None,
    ) -> None:
        cfg = dict(MODEL2)
        if config:
            cfg.update(config)
        self.prior = float(cfg["prior_score"])
        self.prior_weight = float(cfg["prior_weight"])
        # (activity_id, "state", state) / (activity_id, "need", need)
        self._stats: Dict[Tuple[str, str, str], _PairStats] = {}
        for outcome in outcomes:
            self.record(outcome)

    def record(self, outcome: StateOutcome) -> None:
        """Add one past session's outcome to the history."""
        if outcome.subjective_score is None:
            return  # missing feedback never counts as a zero
        score = max(0.0, min(1.0, float(outcome.subjective_score)))
        keys = [(outcome.activity_id, "need", outcome.need)]
        if outcome.state:
            keys.append((outcome.activity_id, "state", outcome.state))
        for key in keys:
            stats = self._stats.get(key)
            if stats is None:
                stats = _PairStats()
                self._stats[key] = stats
            stats.add(score)

    def score_for(
        self,
        activity_id: str,
        *,
        state: Optional[str] = None,
        need: Optional[str] = None,
    ) -> Tuple[Optional[float], int]:
        """Shrunk helpfulness ``(score, n)`` for one key; ``(None, 0)`` if none."""
        if state is not None:
            key = (activity_id, "state", state)
        elif need is not None:
            key = (activity_id, "need", need)
        else:
            return (None, 0)
        stats = self._stats.get(key)
        if stats is None or stats.n == 0:
            return (None, 0)
        n = stats.n
        shrunk = (n * stats.mean + self.prior_weight * self.prior) / (
            n + self.prior_weight
        )
        return (max(0.0, min(1.0, shrunk)), n)

    @property
    def has_feedback(self) -> bool:
        """True once this student has at least one scored session."""
        return any(stats.n > 0 for stats in self._stats.values())

    def lookup(self, activity_id: str, *, state=None, need=None):
        """Adapter matching :data:`app.advisor.features.HistoryLookup`."""
        return self.score_for(activity_id, state=state, need=need)
