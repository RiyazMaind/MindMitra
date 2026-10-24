"""Model 1 — sensor-pattern state estimator (serving-side wrapper).

Loads the Model 1 classifier trained by
``model_training/notebooks/MindMitra_State_Classification.ipynb``
(``mindmitra_state_classifier.joblib``) and turns a window of raw
sensor rows into one aggregated state label + confidence.

What this is — and is not:

    - It IS a sensor-pattern category (NORMAL / MEDIUM / NOT_NORMAL)
      used by the Model 2 advisor as one context feature among many.
    - It is NOT a stress level, a diagnosis, or a student need.  The
      student always selects their own need; a state label alone never
      drives a recommendation, only re-ranks activities that already
      fit the selected need (docs/RECOMMENDATION_ENGINE.md).

Artifact contract (``joblib`` dict, written by Model 1 Phase 7):

    {"pipeline": fitted sklearn Pipeline with predict_proba,
     "classes": [label, ...], "features": [column names]}

Aggregation: per-row class probabilities are averaged across the
window; the label is the argmax of the mean probabilities and the
confidence is that class's mean probability.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Mapping, Optional, Sequence, Union

import joblib

from app.config import MODEL2

# The 10 Model 1 input features, in the training contract's order
# (model_training/config.py CANDIDATE_FEATURES).
STATE_FEATURES = (
    "ir", "bpm", "gsr_adc",
    "ax", "ay", "az",
    "gx", "gy", "gz",
    "accel_magnitude",
)

# Fallback class list when the artifact does not carry one.
STATE_LABELS_DEFAULT = tuple(MODEL2["state_labels"])


@dataclass(frozen=True)
class StatePrediction:
    """One window's aggregated sensor-pattern category."""

    label: str
    confidence: float
    probabilities: Mapping[str, float]
    n_rows: int

    def to_dict(self) -> dict:
        return {
            "label": self.label,
            "confidence": round(self.confidence, 6),
            "probabilities": {
                k: round(v, 6) for k, v in self.probabilities.items()
            },
            "n_rows": self.n_rows,
        }


class StateEstimator:
    """Wraps the Model 1 pipeline for window-level prediction."""

    def __init__(self, pipeline, classes: Sequence[str],
                 features: Sequence[str] = STATE_FEATURES) -> None:
        self.pipeline = pipeline
        self.classes = tuple(classes)
        self.features = tuple(features)

    # ── loading ─────────────────────────────────────────────────────

    @classmethod
    def load(cls, path: Union[str, Path]) -> "StateEstimator":
        path = Path(path)
        if not path.exists():
            raise FileNotFoundError(path)
        payload = joblib.load(path)
        if isinstance(payload, dict):
            try:
                pipeline = payload["pipeline"]
                classes = tuple(payload["classes"])
            except (KeyError, TypeError) as exc:
                raise ValueError(
                    f"invalid Model 1 artifact at {path}: {exc}"
                ) from exc
            features = tuple(payload.get("features", STATE_FEATURES))
        elif hasattr(payload, "predict"):
            # Model 1 Phase 7 format: a bare fitted sklearn Pipeline
            # (joblib dump of the pipeline itself).
            pipeline = payload
            classes = tuple(
                str(c) for c in getattr(payload, "classes_", STATE_LABELS_DEFAULT)
            )
            features = STATE_FEATURES
        else:
            raise ValueError(f"invalid Model 1 artifact at {path}")
        return cls(pipeline, classes, features)

    # ── prediction ──────────────────────────────────────────────────

    def predict(self, rows) -> Optional[StatePrediction]:
        """Aggregate per-row predictions over one window of sensor rows.

        ``rows`` is any sequence of mappings carrying the Model 1
        feature columns (e.g. raw capture rows).  Returns ``None`` when
        the window is empty or any required column is missing — callers
        must then behave exactly as if no state existed.
        """
        matrix = self._to_matrix(rows)
        if matrix is None:
            return None
        probabilities = self._mean_probabilities(matrix)
        best = max(self.classes, key=lambda label: probabilities[label])
        return StatePrediction(
            label=best,
            confidence=probabilities[best],
            probabilities=MappingProxyType(dict(probabilities)),
            n_rows=len(matrix),
        )

    # ── helpers ─────────────────────────────────────────────────────

    def _to_matrix(self, rows):
        """Rows may be mappings (dicts) or attribute-style (RawReading)."""
        matrix = []
        for row in rows:
            try:
                if hasattr(row, "keys"):
                    matrix.append([float(row[name]) for name in self.features])
                else:
                    matrix.append([float(getattr(row, name))
                                   for name in self.features])
            except (KeyError, TypeError, ValueError, AttributeError):
                return None
        return matrix or None

    def _mean_probabilities(self, matrix) -> Mapping[str, float]:
        import numpy as np
        import pandas as pd

        # A DataFrame keeps sklearn's feature-name checks happy (the
        # Model 1 pipeline was fitted on named columns).
        x = pd.DataFrame(np.asarray(matrix, dtype=float),
                         columns=list(self.features))
        if hasattr(self.pipeline, "predict_proba"):
            proba = np.asarray(self.pipeline.predict_proba(x), dtype=float)
            classes = [str(c) for c in getattr(
                self.pipeline, "classes_", self.classes)]
            mean = proba.mean(axis=0)
            raw = dict(zip(classes, mean))
        else:  # fallback: one-hot of hard predictions, mean = fraction
            preds = [str(p) for p in self.pipeline.predict(x)]
            counts: dict = {}
            for p in preds:
                counts[p] = counts.get(p, 0) + 1
            raw = {c: counts.get(c, 0) / len(preds) for c in self.classes}
        # every declared class must be present, even if the model never
        # predicted it, so probabilities always sum to 1 over classes
        probabilities = {label: float(raw.get(label, 0.0))
                         for label in self.classes}
        total = sum(probabilities.values())
        if total > 0:
            probabilities = {k: v / total for k, v in probabilities.items()}
        return MappingProxyType(probabilities)
