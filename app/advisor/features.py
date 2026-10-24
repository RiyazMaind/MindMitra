"""Model 2 advisor feature schema — the single source of truth.

Both the trainer (``model_training/train_model2.py``) and the live
recommendation engine build feature rows through this module, so
training and serving can never silently drift apart.  The artifact
itself stores the schema it was trained with, and
:class:`~app.advisor.predictor.HelpfulnessPredictor` refuses to serve
an artifact whose stored schema differs from the live builder.

One feature row describes one *candidate* recommendation:

    - Model 1 sensor-pattern category as a one-hot (``state__*``);
      all-zero when no state is available.  This is a context signal
      only — never a diagnosis and never a substitute for the
      student-selected need (docs/RECOMMENDATION_ENGINE.md).
    - The student-selected need as a one-hot (``need__*``).
    - The candidate activity as a one-hot (``activity__*``).
    - ``time_fraction`` — available time normalized to [0, 1].
    - Shrunk history features for this student's *past* sessions with
      this activity, keyed by state and by need (``state_hist_*``,
      ``need_hist_*``); neutral priors before any history exists.

See docs/RECOMMENDATION_ENGINE.md.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Dict, Mapping, Optional, Tuple

from app.activities import default_catalog
from app.config import MODEL2, NEEDS

FEATURE_VERSION = "advisor-features-v1"

# History lookup signature: (activity_id, state=..., need=...) ->
# (shrunk_score_or_None, n_observations)
HistoryLookup = Callable[..., Tuple[Optional[float], int]]

_STATE_LABELS: Tuple[str, ...] = tuple(MODEL2["state_labels"])
_NEEDS: Tuple[str, ...] = tuple(NEEDS)
_ACTIVITY_IDS: Tuple[str, ...] = tuple(
    a.activity_id for a in default_catalog().list(active_only=False)
)


@dataclass(frozen=True)
class AdvisorContext:
    """Everything about the current moment that Model 2 may use."""

    state: Optional[str] = None
    need: str = ""
    available_time_seconds: Optional[int] = None


def feature_names() -> Tuple[str, ...]:
    """Ordered feature-column names; part of the artifact contract."""
    names = [f"state__{s}" for s in _STATE_LABELS]
    names += [f"need__{n}" for n in _NEEDS]
    names += [f"activity__{a}" for a in _ACTIVITY_IDS]
    names += [
        "time_fraction",
        "state_hist_score",
        "state_hist_n",
        "need_hist_score",
        "need_hist_n",
    ]
    return tuple(names)


def build_feature_row(
    context: AdvisorContext,
    *,
    activity_id: str,
    history_lookup: Optional[HistoryLookup] = None,
) -> Dict[str, float]:
    """Build one feature row for a candidate activity.

    ``history_lookup`` returns ``(shrunk_score, n)`` for a key; when it
    returns ``(None, 0)`` — or is omitted — the neutral prior is used so
    every candidate stays comparable (same rule as Phase B).
    """
    if activity_id not in _ACTIVITY_IDS:
        raise ValueError(f"unknown activity_id: {activity_id!r}")

    row: Dict[str, float] = {name: 0.0 for name in feature_names()}

    if context.state in _STATE_LABELS:
        row[f"state__{context.state}"] = 1.0
    if context.need in _NEEDS:
        row[f"need__{context.need}"] = 1.0
    row[f"activity__{activity_id}"] = 1.0

    cap = float(MODEL2["time_cap_seconds"])
    if context.available_time_seconds is None:
        row["time_fraction"] = 0.5  # neutral: time is unconstrained
    else:
        row["time_fraction"] = max(0.0, min(1.0, context.available_time_seconds / cap))

    prior = float(MODEL2["prior_score"])
    max_n = 20.0
    if history_lookup is not None:
        state_score, state_n = history_lookup(activity_id, state=context.state)
        need_score, need_n = history_lookup(activity_id, need=context.need)
    else:
        state_score, state_n = None, 0
        need_score, need_n = None, 0

    row["state_hist_score"] = prior if state_score is None else float(state_score)
    row["state_hist_n"] = min(float(state_n), max_n) / max_n
    row["need_hist_score"] = prior if need_score is None else float(need_score)
    row["need_hist_n"] = min(float(need_n), max_n) / max_n
    return row


def build_feature_rows(
    context: AdvisorContext,
    activity_ids,
    history_lookup: Optional[HistoryLookup] = None,
) -> Dict[str, Dict[str, float]]:
    """Build one feature row per candidate activity (same order rules)."""
    return {
        activity_id: build_feature_row(
            context, activity_id=activity_id, history_lookup=history_lookup
        )
        for activity_id in activity_ids
    }


def as_vector(row: Mapping[str, float]):
    """Feature row -> 1-D vector in :func:`feature_names` order."""
    import numpy as np

    return np.array([row[name] for name in feature_names()], dtype=float)
