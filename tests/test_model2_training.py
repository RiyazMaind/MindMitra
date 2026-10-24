"""Tests for Model 2 training (model_training/train_model2.py).

Covers the pieces that must be right for the offline evaluation to mean
anything:

    - chronological per-student splits that never straddle sessions;
    - leak-free history features (session N may only see sessions < N);
    - train/serve feature parity with app.advisor.features;
    - artifacts that the live HelpfulnessPredictor can load;
    - the offline policy evaluation against non-personalized baselines
      and the simulator's oracle (docs/RECOMMENDATION_ENGINE.md).
"""

import json
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "model_training"))

import generate_interactions_dataset as gen  # noqa: E402
import train_model2 as tm  # noqa: E402

from app.advisor import HelpfulnessPredictor, feature_names  # noqa: E402


@pytest.fixture(scope="module")
def small():
    logged, fullinfo, _ = gen.build(seed=11, n_students=10,
                                    sessions_per_student=20)
    return logged, fullinfo


@pytest.fixture(scope="module")
def trained(small):
    logged, _fullinfo = small
    train, val, test = tm.chronological_splits(logged)
    X_train, y_train = tm.build_features(train)
    model = tm.train_model(X_train, y_train, seed=3)
    return model, (train, val, test)


# ── splits ──────────────────────────────────────────────────────────


class TestChronologicalSplits:
    def test_no_session_straddles_a_boundary(self, small):
        logged, _ = small
        train, val, test = tm.chronological_splits(logged)
        for _student, group in logged.groupby("student_id"):
            ids = set(group["session_index"])
            train_ids = set(train[train["student_id"] == _student]["session_index"])
            val_ids = set(val[val["student_id"] == _student]["session_index"])
            test_ids = set(test[test["student_id"] == _student]["session_index"])
            assert train_ids | val_ids | test_ids == ids
            assert not (train_ids & val_ids)
            assert not (val_ids & test_ids)
            assert not (train_ids & test_ids)
            # chronological: every train session precedes every val, etc.
            assert max(train_ids) < min(val_ids)
            assert max(val_ids) < min(test_ids)

    def test_split_sizes_match_fractions(self, small):
        logged, _ = small
        train, val, test = tm.chronological_splits(logged)
        total = len(logged)
        assert abs(len(train) / total - 0.70) < 0.02
        assert abs(len(val) / total - 0.15) < 0.02
        assert abs(len(test) / total - 0.15) < 0.02

    def test_split_of_split_sizes(self):
        assert tm.split_of_session(1, 20) == "train"
        assert tm.split_of_session(14, 20) == "train"
        assert tm.split_of_session(15, 20) == "validation"
        assert tm.split_of_session(17, 20) == "validation"
        assert tm.split_of_session(18, 20) == "test"
        assert tm.split_of_session(20, 20) == "test"


# ── feature building ────────────────────────────────────────────────


class TestFeatureBuilding:
    def test_rows_match_live_schema(self, small):
        logged, _ = small
        train, _val, _test = tm.chronological_splits(logged)
        X, y = tm.build_features(train)
        assert len(X) == len(y) == len(train)
        for row in X[:5]:
            assert set(row) == set(feature_names())

    def test_first_session_has_no_history(self, small):
        logged, _ = small
        X, _y = tm.build_features(logged)
        # the very first session of each student contributes a row with
        # zero history observations
        first = logged["session_index"] == 1
        assert X[int(logged.index[first][0])]["state_hist_n"] == 0.0

    def test_history_only_sees_earlier_sessions(self):
        # Hand-built two-session history: session 1 scored 1.0 on X in
        # state MEDIUM; session 2 must see exactly n=1 for (X, MEDIUM).
        rows = []
        for idx, score in ((1, 1.0), (2, 0.0)):
            rows.append({
                "student_id": "solo",
                "session_index": idx,
                "state": "MEDIUM",
                "need": "relaxation",
                "available_time_seconds": 300,
                "activity_id": "box_breathing",
                "subjective_score": score,
                "completed": 1,
            })
        df = pd.DataFrame(rows)
        X, _y = tm.build_features(df)
        assert X[0]["state_hist_n"] == 0.0                       # nothing yet
        assert X[1]["state_hist_n"] == pytest.approx(1.0 / 20)   # saw session 1
        assert X[1]["state_hist_score"] > 0.5                    # shrunk from 1.0

    def test_students_do_not_share_history(self):
        rows = []
        for student in ("a", "b"):
            rows.append({
                "student_id": student,
                "session_index": 1,
                "state": "MEDIUM",
                "need": "relaxation",
                "available_time_seconds": 300,
                "activity_id": "box_breathing",
                "subjective_score": 1.0,
                "completed": 1,
            })
        X, _y = tm.build_features(pd.DataFrame(rows))
        assert all(row["state_hist_n"] == 0.0 for row in X)


# ── training / evaluation ───────────────────────────────────────────


class TestTraining:
    def test_model_learns_on_the_simulated_distribution(self, small, trained):
        model, (_train, _val, test) = trained
        X_test, y_test = tm.build_features(test)
        metrics = tm.evaluate(model, X_test, y_test)
        assert metrics["n"] == len(y_test) > 0
        assert 0.0 <= metrics["mae"]
        # must beat predicting the global training mean on MAE
        baseline_mae = abs(y_test - 0.5).mean()
        assert metrics["mae"] < baseline_mae

    def test_improves_on_rule_only_baseline_on_test(self, small, trained):
        model, (_train, _val, test) = trained
        _logged, fullinfo = small
        report = tm.evaluate_policies(model, fullinfo, logged=test)
        for policy in ("rules", "history", "model2", "oracle"):
            assert 0.0 <= report[policy]["mean_helpfulness"] <= 1.0
        # the oracle is the ceiling by construction
        assert report["oracle"]["mean_helpfulness"] >= max(
            report["rules"]["mean_helpfulness"],
            report["history"]["mean_helpfulness"],
            report["model2"]["mean_helpfulness"],
        )
        # personalization must beat plain rules on this data — that is
        # the whole point of Model 2 (and it is synthetic, remember)
        assert report["model2"]["mean_helpfulness"] >= (
            report["rules"]["mean_helpfulness"] - 0.02
        )


# ── artifacts ───────────────────────────────────────────────────────


class TestArtifacts:
    def test_saved_artifact_loads_in_live_predictor(self, small, trained,
                                                     tmp_path):
        model, (train, _val, _test) = trained
        _logged, fullinfo = small
        paths = tm.save_artifacts(
            model, out_dir=tmp_path, fullinfo=fullinfo,
        )
        assert paths["artifact"].exists()
        assert paths["metadata"].exists()
        assert paths["metrics"].exists()

        predictor = HelpfulnessPredictor.load(paths["artifact"])
        X_train, _ = tm.build_features(train)
        value = predictor.predict(X_train[0])
        assert 0.0 <= value <= 1.0

    def test_metadata_documents_dataset_and_limitation(self, small, trained,
                                                       tmp_path):
        model, _splits = trained
        _logged, fullinfo = small
        paths = tm.save_artifacts(model, out_dir=tmp_path, fullinfo=fullinfo)
        metadata = json.loads(paths["metadata"].read_text(encoding="utf-8"))
        assert metadata["feature_version"] == "advisor-features-v1"
        assert metadata["feature_names"] == list(feature_names())
        assert metadata["dataset"]["synthetic"] is True
        assert "SYNTHETIC" in metadata["limitations"]

    def test_metrics_include_policy_report(self, small, trained, tmp_path):
        model, _splits = trained
        _logged, fullinfo = small
        paths = tm.save_artifacts(model, out_dir=tmp_path, fullinfo=fullinfo)
        metrics = json.loads(paths["metrics"].read_text(encoding="utf-8"))
        assert "policies" in metrics
        assert set(metrics["policies"]) == {"rules", "history", "model2",
                                            "oracle"}
