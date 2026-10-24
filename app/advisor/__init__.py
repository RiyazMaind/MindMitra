"""Model 2 advisor — state-aware, history-aware activity helpfulness.

Public surface:

    - :class:`AdvisorContext` / :func:`build_feature_row` — the feature
      schema shared by training and serving (``advisor.features``);
    - :class:`OutcomeHistory` — shrunk per-student past outcomes
      keyed by (activity, state) and (activity, need) (``advisor.history``);
    - :class:`HelpfulnessPredictor` — serves the Model 2 artifact
      (``advisor.predictor``);
    - :class:`StateEstimator` — Model 1 sensor-pattern prediction for a
      window of raw readings (``advisor.state``);
    - :func:`load_default_advisor` — convenience loader for the default
      artifact locations; returns ``None`` components when artifacts
      are absent so callers fall back to Phase A/B behaviour.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional, Tuple

from app.advisor.features import (
    FEATURE_VERSION,
    AdvisorContext,
    build_feature_row,
    build_feature_rows,
    feature_names,
)
from app.advisor.history import OutcomeHistory, StateOutcome
from app.advisor.predictor import HelpfulnessPredictor
from app.advisor.state import STATE_FEATURES, StateEstimator, StatePrediction
from app.config import MODEL2

# model_training/artifacts relative to the repository root
_ARTIFACTS_DIR = Path(__file__).resolve().parents[2] / "model_training" / "artifacts"


def default_artifact_path(filename: str, env_var: str) -> Path:
    """Resolve an artifact path: environment override wins, else default."""
    override = os.environ.get(env_var)
    if override:
        return Path(override)
    return _ARTIFACTS_DIR / filename


def load_default_advisor() -> Tuple[Optional[StateEstimator],
                                    Optional[HelpfulnessPredictor]]:
    """Load (state estimator, helpfulness predictor) from default paths.

    Missing artifacts are not an error: the component is returned as
    ``None`` and the recommendation engine falls back to Phase A/B.
    """
    state_path = default_artifact_path(
        MODEL2["state_artifact_filename"], MODEL2["state_artifact_env_var"]
    )
    model2_path = default_artifact_path(
        MODEL2["artifact_filename"], MODEL2["artifact_env_var"]
    )
    estimator = (
        StateEstimator.load(state_path) if state_path.exists() else None
    )
    predictor = (
        HelpfulnessPredictor.load(model2_path) if model2_path.exists() else None
    )
    return estimator, predictor


__all__ = [
    "FEATURE_VERSION",
    "STATE_FEATURES",
    "AdvisorContext",
    "HelpfulnessPredictor",
    "OutcomeHistory",
    "StateEstimator",
    "StateOutcome",
    "StatePrediction",
    "build_feature_row",
    "build_feature_rows",
    "default_artifact_path",
    "feature_names",
    "load_default_advisor",
]
