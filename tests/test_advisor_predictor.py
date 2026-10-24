"""Tests for the Model 2 helpfulness predictor and Model 1 state estimator.

Both are thin wrappers around joblib artifacts:

* :class:`HelpfulnessPredictor` loads the Model 2 regressor trained by
  model_training/train_model2.py and predicts expected helpfulness in
  [0, 1] for one (context, activity) feature row.  It refuses artifacts
  whose stored feature schema does not match the live feature builder,
  so training and serving can never silently drift.
* :class:`StateEstimator` loads the Model 1 classifier
  (model_training/artifacts/mindmitra_state_classifier.joblib) and
  aggregates per-row predictions over a sensor window into one state
  label + confidence.  A state label is a *sensor-pattern category*
  used only as recommendation context; it is not a diagnosis.

See docs/RECOMMENDATION_ENGINE.md.
"""

from types import SimpleNamespace

import joblib
import numpy as np
import pytest

from app.advisor.features import feature_names
from app.advisor.predictor import HelpfulnessRegressor, HelpfulnessPredictor
from app.advisor.state import STATE_FEATURES, StateEstimator, StatePrediction


# ── HelpfulnessRegressor / HelpfulnessPredictor ─────────────────────


class _ConstantRegressor:
    """Minimal stand-in for a fitted scikit-learn regressor."""

    def __init__(self, value: float) -> None:
        self.value = value

    def predict(self, X):
        return np.full(len(X), self.value)


class _ArrayRegressor:
    """Predicts from one specific column so tests can prove column order."""

    def __init__(self, column: str) -> None:
        self.column = column

    def predict(self, X):
        idx = list(feature_names()).index(self.column)
        return np.array([row[idx] for row in X])


class _Pipe:
    """Module-level sklearn-like wrapper so the artifact pickles cleanly."""

    def __init__(self, regressor) -> None:
        self.regressor = regressor

    def predict(self, rows):
        return self.regressor.predict(rows)


def _vectorize(regressor):
    """Turn single-row predict into a row-list pipeline (sklearn-like)."""
    return _Pipe(regressor)


def write_artifact(tmp_path, regressor, *, feature_names_=None, version="t"):
    path = tmp_path / "model2.joblib"
    joblib.dump(
        {
            "pipeline": _vectorize(regressor),
            "feature_names": list(feature_names_ or feature_names()),
            "version": version,
        },
        path,
    )
    return path


def row(state="MEDIUM", need="focus", activity="box_breathing",
        time_seconds=300):
    from app.advisor.features import AdvisorContext, build_feature_row
    return build_feature_row(
        AdvisorContext(state=state, need=need, available_time_seconds=time_seconds),
        activity_id=activity,
    )


def _tmp():
    import tempfile
    from pathlib import Path
    d = tempfile.mkdtemp()
    return Path(d)


def test_predict_returns_model_output_in_unit_interval():
    path = write_artifact(_tmp(), _ConstantRegressor(0.75))
    predictor = HelpfulnessPredictor.load(path)
    value = predictor.predict(row())
    assert value == pytest.approx(0.75)
    assert 0.0 <= value <= 1.0


def test_predictor_clips_extreme_model_output():
    path = write_artifact(_tmp(), _ConstantRegressor(1.8))
    predictor = HelpfulnessPredictor.load(path)
    assert predictor.predict(row()) == 1.0

    path = write_artifact(_tmp(), _ConstantRegressor(-0.4))
    assert HelpfulnessPredictor.load(path).predict(row()) == 0.0


def test_predictor_feeds_features_in_documented_column_order():
    path = write_artifact(_tmp(), _ArrayRegressor("need__focus"))
    predictor = HelpfulnessPredictor.load(path)
    assert predictor.predict(row(need="focus")) == pytest.approx(1.0)
    assert predictor.predict(row(need="break")) == pytest.approx(0.0)


def test_predictor_rejects_artifact_with_stale_feature_schema():
    stale = list(feature_names())[:-1]  # missing last column
    path = write_artifact(_tmp(), _ConstantRegressor(0.5), feature_names_=stale)
    with pytest.raises(ValueError):
        HelpfulnessPredictor.load(path)


def test_missing_artifact_raises_file_not_found():
    from pathlib import Path
    with pytest.raises(FileNotFoundError):
        HelpfulnessPredictor.load(Path("does-not-exist.joblib"))


# ── StateEstimator (Model 1 wrapper) ────────────────────────────────


class _FakeModel1:
    """Per-row classifier over the 10 Model 1 feature columns."""

    _BPM_IDX = list(STATE_FEATURES).index("bpm")

    def __init__(self, classes=("MEDIUM", "NORMAL", "NOT_NORMAL")):
        self.classes_ = np.array(classes)

    def predict_proba(self, rows):
        values = rows.to_numpy() if hasattr(rows, "to_numpy") else list(rows)
        out = []
        for r in values:
            # rows are numeric vectors: bpm high -> MEDIUM, else NORMAL
            bpm = float(r[self._BPM_IDX])
            medium = min(1.0, max(0.0, (bpm - 60.0) / 60.0))
            p_medium = 0.1 + 0.8 * medium
            rest = (1.0 - p_medium) / 2.0
            # column order matches self.classes_ = (MEDIUM, NORMAL, NOT_NORMAL)
            out.append([p_medium, rest, rest])
        return np.array(out)

    def predict(self, rows):
        proba = self.predict_proba(rows)
        return [self.classes_[int(i)] for i in proba.argmax(axis=1)]


def write_model1_artifact(tmp_path, model=None, classes=None):
    model = model or _FakeModel1()
    path = tmp_path / "model1.joblib"
    joblib.dump(
        {
            "pipeline": model,
            "classes": list(classes if classes is not None else model.classes_),
            "features": list(STATE_FEATURES),
        },
        path,
    )
    return path


def sensor_rows(n=5, bpm=120.0):
    return [
        {
            "ir": 100000.0, "bpm": bpm, "gsr_adc": 2000.0,
            "ax": 0.0, "ay": 0.0, "az": 1.0,
            "gx": 0.0, "gy": 0.0, "gz": 0.0, "accel_magnitude": 1.0,
        }
        for _ in range(n)
    ]


def test_state_estimator_aggregates_rows_into_label_and_confidence():
    estimator = StateEstimator.load(write_model1_artifact(_tmp()))
    prediction = estimator.predict(sensor_rows(bpm=120.0))
    assert isinstance(prediction, StatePrediction)
    assert prediction.label == "MEDIUM"
    assert 0.0 < prediction.confidence <= 1.0
    assert prediction.n_rows == 5
    # probabilities sum to one over the model's classes
    assert sum(prediction.probabilities.values()) == pytest.approx(1.0)


def test_state_estimator_handles_calm_window():
    estimator = StateEstimator.load(write_model1_artifact(_tmp()))
    prediction = estimator.predict(sensor_rows(bpm=60.0))
    assert prediction.label in {"NORMAL", "MEDIUM", "NOT_NORMAL"}


def test_state_estimator_returns_none_for_empty_window():
    estimator = StateEstimator.load(write_model1_artifact(_tmp()))
    assert estimator.predict([]) is None


def test_state_estimator_accepts_attribute_style_rows():
    # Raw capture rows are RawReading dataclasses, not mappings.
    estimator = StateEstimator.load(write_model1_artifact(_tmp()))
    rows = [SimpleNamespace(**r) for r in sensor_rows(bpm=120.0)]
    prediction = estimator.predict(rows)
    assert prediction.label == "MEDIUM"
    assert prediction.n_rows == len(rows)


def test_state_estimator_missing_columns_returns_none():
    estimator = StateEstimator.load(write_model1_artifact(_tmp()))
    assert estimator.predict([{"bpm": 70.0}]) is None
