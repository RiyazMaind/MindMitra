"""Model 2 — helpfulness predictor (serving-side wrapper).

Loads the regressor trained by ``model_training/train_model2.py`` and
predicts how helpful an activity is likely to be for this student in
this moment, in [0, 1].

Artifact contract (``joblib`` dict):

    {"pipeline": fitted sklearn-like estimator,
     "feature_names": [ordered column names],   # app.advisor.features
     "version": str}

The stored ``feature_names`` must exactly match the live
:func:`app.advisor.features.feature_names`; a mismatch raises
``ValueError`` at load time so a stale artifact can never be served
against silently different features.

A prediction is an *estimate of expected helpfulness*, not proof that an
activity will help; it may only re-rank activities that already fit the
student-selected need (docs/RECOMMENDATION_ENGINE.md).
"""

from __future__ import annotations

from pathlib import Path
from typing import Mapping, Optional, Sequence, Union

import joblib

from app.advisor.features import feature_names


class HelpfulnessRegressor:
    """Minimal fitted-regressor interface (sklearn pipelines satisfy it)."""

    def predict(self, rows) -> Sequence[float]:
        raise NotImplementedError


class HelpfulnessPredictor:
    """Serves Model 2 predictions for one feature row at a time."""

    def __init__(self, pipeline, *, version: str,
                 feature_schema: Sequence[str]) -> None:
        self.pipeline = pipeline
        self.version = version
        self.feature_schema = tuple(feature_schema)
        live = feature_names()
        if self.feature_schema != live:
            raise ValueError(
                "Model 2 artifact feature schema does not match the live "
                f"feature builder (artifact has {len(self.feature_schema)} "
                f"columns, live has {len(live)}); retrain the artifact with "
                "model_training/train_model2.py"
            )

    # ── loading ─────────────────────────────────────────────────────

    @classmethod
    def load(cls, path: Union[str, Path]) -> "HelpfulnessPredictor":
        path = Path(path)
        if not path.exists():
            raise FileNotFoundError(path)
        payload = joblib.load(path)
        try:
            pipeline = payload["pipeline"]
            schema = tuple(payload["feature_names"])
            version = str(payload.get("version", "unknown"))
        except (KeyError, TypeError) as exc:
            raise ValueError(f"invalid Model 2 artifact at {path}: {exc}") from exc
        return cls(pipeline, version=version, feature_schema=schema)

    # ── prediction ──────────────────────────────────────────────────

    def predict(self, feature_row: Mapping[str, float]) -> float:
        """Expected helpfulness in [0, 1] for one candidate feature row."""
        import numpy as np

        vector = np.array(
            [[feature_row[name] for name in self.feature_schema]], dtype=float
        )
        value = float(self.pipeline.predict(vector)[0])
        return max(0.0, min(1.0, value))

    def predict_many(self, feature_rows: Mapping[str, Mapping[str, float]]
                     ) -> Optional[dict]:
        """Predict for several candidates keyed by activity_id."""
        import numpy as np

        if not feature_rows:
            return {}
        ids = list(feature_rows)
        matrix = np.array(
            [
                [feature_rows[a][name] for name in self.feature_schema]
                for a in ids
            ],
            dtype=float,
        )
        values = self.pipeline.predict(matrix)
        return {
            activity_id: max(0.0, min(1.0, float(v)))
            for activity_id, v in zip(ids, values)
        }
