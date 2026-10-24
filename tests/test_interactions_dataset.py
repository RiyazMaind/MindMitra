"""Tests for the Model 2 synthetic interaction dataset generator.

Model 2 needs training data of the form (state, need, activity, past
outcome).  No real interaction log exists yet, so
``model_training/generate_interleaved_dataset.py``'s sibling
``generate_interactions_dataset.py`` simulates students, states, needs,
activity choices and outcomes from a *documented hidden ground truth*
(a per-category state-benefit table plus per-student affinities and
noise).

Two files are produced:

* the **logged** CSV — one row per simulated session, exactly what the
  app would have recorded (only the chosen activity's outcome);
* the **full-information** CSV — every candidate activity's outcome per
  session, used ONLY for offline policy evaluation against baselines.

Both are synthetic.  They validate the pipeline only; their metrics are
not real-world effectiveness claims (same limitation as Model 1).

See model_training/data/README_interactions.md.
"""

import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "model_training"))

import generate_interactions_dataset as gen  # noqa: E402

from app.config import MODEL2, NEEDS  # noqa: E402

STATE_LABELS = set(MODEL2["state_labels"])
NEED_LABELS = set(NEEDS)


@pytest.fixture(scope="module")
def built():
    return gen.build(seed=123, n_students=8, sessions_per_student=10)


@pytest.fixture(scope="module")
def logged(built):
    logged, _fullinfo, _meta = built
    return logged


@pytest.fixture(scope="module")
def fullinfo(built):
    _logged, fullinfo, _meta = built
    return fullinfo


# ── contract ────────────────────────────────────────────────────────


class TestContract:
    def test_logged_columns_match_contract(self, logged):
        assert list(logged.columns) == gen.EXPECTED_COLUMNS

    def test_fullinfo_columns_match_contract(self, fullinfo):
        assert list(fullinfo.columns) == gen.FULLINFO_EXPECTED_COLUMNS

    def test_row_counts(self, logged, fullinfo):
        assert len(logged) == 8 * 10
        # every session contributes one row per fitting candidate
        assert len(fullinfo) >= len(logged)

    def test_value_ranges(self, logged):
        assert set(logged["state"]) <= STATE_LABELS
        assert set(logged["need"]) <= NEED_LABELS
        assert logged["subjective_score"].between(0.0, 1.0).all()
        assert logged["subjective_rating"].between(0.0, 1.0).all()
        assert set(logged["completed"]) <= {0, 1}
        assert set(logged["subjective_helped"]) <= {0, 1}
        reliable = logged["physiological_reliable"]
        assert set(reliable.dropna().astype(int)) <= {0, 1}
        # reliability is missing exactly when the session was skipped
        assert reliable.isna().tolist() == (
            logged["completed"] == 0
        ).tolist()
        physiological = pd.to_numeric(
            logged["physiological_score"], errors="coerce"
        ).dropna()
        assert physiological.between(0.0, 1.0).all()

    def test_activity_ids_come_from_the_app_catalogue(self, logged, fullinfo):
        from app.activities import default_catalog
        ids = {a.activity_id for a in default_catalog().list(active_only=False)}
        assert set(logged["activity_id"]) <= ids
        assert set(fullinfo["activity_id"]) <= ids


# ── structure ───────────────────────────────────────────────────────


class TestStructure:
    def test_session_indices_are_contiguous_per_student(self, logged):
        for _student, group in logged.groupby("student_id"):
            assert list(group["session_index"]) == list(
                range(1, len(group) + 1)
            )

    def test_labels_and_catalogue_are_covered(self, logged):
        assert set(logged["state"]) == STATE_LABELS
        assert set(logged["need"]) == NEED_LABELS
        assert logged["activity_id"].nunique() >= 4

    def test_fullinfo_lists_all_fitting_candidates(self, fullinfo):
        from app.activities import default_catalog
        catalog = default_catalog()
        for (_student, _idx), group in fullinfo.groupby(
            ["student_id", "session_index"]
        ):
            need = group["need"].iloc[0]
            time_s = int(group["available_time_seconds"].iloc[0])
            expected = {
                a.activity_id
                for a in catalog.for_need(need, available_time_seconds=time_s)
            }
            assert set(group["activity_id"]) == expected

    def test_logged_choice_matches_fullinfo_outcome(self, logged, fullinfo):
        merged = logged.merge(
            fullinfo,
            on=["student_id", "session_index", "activity_id"],
            suffixes=("_logged", "_full"),
        )
        assert len(merged) == len(logged)  # every chosen row is in fullinfo
        assert (
            merged["subjective_score_logged"].round(6)
            == merged["subjective_score_full"].round(6)
        ).all()


# ── reproducibility ─────────────────────────────────────────────────


class TestReproducibility:
    def test_same_seed_same_frames(self):
        a_logged, a_full, _ = gen.build(seed=7, n_students=4,
                                        sessions_per_student=6)
        b_logged, b_full, _ = gen.build(seed=7, n_students=4,
                                        sessions_per_student=6)
        pd.testing.assert_frame_equal(a_logged, b_logged)
        pd.testing.assert_frame_equal(a_full, b_full)

    def test_different_seed_different_frames(self):
        a_logged, _, _ = gen.build(seed=7, n_students=4, sessions_per_student=6)
        b_logged, _, _ = gen.build(seed=8, n_students=4, sessions_per_student=6)
        assert not a_logged["activity_id"].equals(b_logged["activity_id"])

    def test_manifest_records_provenance(self, tmp_path):
        manifest = gen.write(
            tmp_path, seed=99, n_students=4, sessions_per_student=6
        )
        assert manifest["seed"] == 99
        assert manifest["n_students"] == 4
        assert manifest["logged_rows"] == 24
        assert len(manifest["logged_sha256"]) == 64
        assert len(manifest["fullinfo_sha256"]) == 64
        assert (tmp_path / gen.LOGGED_FILENAME).exists()
        assert (tmp_path / gen.FULLINFO_FILENAME).exists()
        assert "SYNTHETIC" in manifest["text"]

    def test_manifest_states_the_hidden_ground_truth(self, tmp_path):
        manifest = gen.write(
            tmp_path, seed=1, n_students=3, sessions_per_student=4
        )
        assert "ground truth" in manifest["text"].lower()


# ── hidden ground truth behaves as documented ───────────────────────


class TestGroundTruth:
    def test_state_influences_latent_helpfulness(self, fullinfo):
        """The hidden rule: category x state interaction must exist."""
        from app.activities import default_catalog
        catalog = default_catalog()
        category = {
            a.activity_id: a.category
            for a in catalog.list(active_only=False)
        }
        fullinfo = fullinfo.copy()
        fullinfo["category"] = fullinfo["activity_id"].map(category)
        means = fullinfo.groupby(["category", "state"])["latent_helpfulness"].mean()
        # breathing in MEDIUM moments should beat stretching in MEDIUM
        # moments (the curated state-benefit table says so)
        if ("breathing", "MEDIUM") in means.index and ("stretching", "MEDIUM") in means.index:
            assert means[("breathing", "MEDIUM")] > means[("stretching", "MEDIUM")]

    def test_latent_helpfulness_in_unit_interval(self, fullinfo):
        assert fullinfo["latent_helpfulness"].between(0.0, 1.0).all()

    def test_more_completed_sessions_when_more_helpful(self, logged):
        high = logged[logged["subjective_score"] >= 0.7]["completed"].mean()
        low = logged[logged["subjective_score"] < 0.3]["completed"].mean()
        assert high > low
