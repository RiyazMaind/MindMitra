"""
Tests for the interleaved-session dataset generator
====================================================
Roadmap Phase 4 (model_training/roadmap.md): the training CSV must be the
original rows re-laid into interleaved sessions, so that

  * every chronological 70/15/15 split contains all three classes,
  * no session straddles a split boundary (no near-duplicate neighbours
    leaking between training and evaluation),
  * sensor values are untouched - only the recording order changes.

Everything is read from model_training/data; no hardware or network needed.
"""

import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "model_training"))

import generate_interleaved_dataset as gen  # noqa: E402


# ── Fixtures ─────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def source() -> pd.DataFrame:
    return pd.read_csv(gen.SOURCE_PATH)


@pytest.fixture(scope="module")
def generated() -> pd.DataFrame:
    return pd.read_csv(gen.OUTPUT_PATH)


@pytest.fixture(scope="module")
def built() -> tuple[pd.DataFrame, dict]:
    """Fresh in-memory build: also proves the CSV on disk is reproducible."""
    return gen.build()


def split_slices(frame: pd.DataFrame) -> dict[str, pd.DataFrame]:
    train_end, val_end = gen.split_boundaries(len(frame))
    return {
        "train": frame.iloc[:train_end],
        "validation": frame.iloc[train_end:val_end],
        "test": frame.iloc[val_end:],
    }


# ── Contract ─────────────────────────────────────────────────────────


class TestContract:
    """The derived file must keep the documented CSV contract."""

    def test_columns_match_contract(self, generated):
        assert list(generated.columns) == gen.EXPECTED_COLUMNS

    def test_row_count_unchanged(self, source, generated):
        assert len(generated) == len(source) == 6000

    def test_labels_unchanged_and_balanced(self, source, generated):
        before = source[gen.TARGET].value_counts().to_dict()
        after = generated[gen.TARGET].value_counts().to_dict()
        assert before == after
        assert set(after.values()) == {2000}


# ── Provenance ───────────────────────────────────────────────────────


class TestProvenance:
    """Only order may change: values must be byte-for-byte identical."""

    def test_same_rows_ignoring_timestamp(self, source, generated):
        assert gen._row_multiset(source) == gen._row_multiset(generated)

    def test_rows_were_reassigned_in_time(self, source, generated):
        """Timeline values match the source (same base, same 1 Hz cadence), but
        they no longer hold the same rows: 70% of timestamps now carry a
        different class, which is the entire point of the re-ordering."""
        source_by_time = dict(zip(source[gen.TIMESTAMP], source[gen.TARGET]))
        generated_by_time = dict(zip(generated[gen.TIMESTAMP], generated[gen.TARGET]))
        assert set(source_by_time) == set(generated_by_time), "timeline itself changed"
        changed = sum(
            source_by_time[t] != generated_by_time[t] for t in source_by_time
        )
        assert changed >= int(0.6 * len(source_by_time)), (
            f"only {changed} of {len(source_by_time)} timestamps changed class"
        )


# ── Timeline ─────────────────────────────────────────────────────────


class TestTimeline:
    """Chronological, uniform 1 Hz, no duplicates."""

    def test_strictly_increasing(self, generated):
        assert generated[gen.TIMESTAMP].is_monotonic_increasing

    def test_uniform_one_second_step(self, generated):
        steps = generated[gen.TIMESTAMP].diff().dropna()
        assert (steps == gen.STEP_MS).all()

    def test_no_duplicate_timestamps(self, generated):
        assert not generated[gen.TIMESTAMP].duplicated().any()


# ── Session structure ────────────────────────────────────────────────


class TestSessions:
    """60 contiguous sessions of equal length, never two alike side by side."""

    def test_sixty_sessions_of_session_length(self, generated):
        block_id = (generated[gen.TARGET] != generated[gen.TARGET].shift()).cumsum()
        sizes = generated.groupby(block_id).size()
        assert len(sizes) == len(generated) // gen.SESSION_LENGTH
        assert (sizes == gen.SESSION_LENGTH).all()

    def test_no_adjacent_sessions_share_a_label(self, generated):
        block_id = (generated[gen.TARGET] != generated[gen.TARGET].shift()).cumsum()
        block_labels = generated.groupby(block_id)[gen.TARGET].first().tolist()
        adjacent = [
            (a, b) for a, b in zip(block_labels, block_labels[1:]) if a == b
        ]
        assert adjacent == []

    def test_every_class_gets_twenty_sessions(self, generated):
        block_id = (generated[gen.TARGET] != generated[gen.TARGET].shift()).cumsum()
        per_class = generated.groupby(block_id)[gen.TARGET].first().value_counts()
        assert per_class.to_dict() == {label: 20 for label in gen.CLASS_LABELS}


# ── Split guarantees ─────────────────────────────────────────────────


class TestSplits:
    """A chronological 70/15/15 split must be usable for model selection."""

    def test_boundaries_fall_on_session_boundaries(self, generated):
        train_end, val_end = gen.split_boundaries(len(generated))
        assert train_end % gen.SESSION_LENGTH == 0
        assert val_end % gen.SESSION_LENGTH == 0

    def test_no_session_straddles_a_split(self, generated):
        train_end, val_end = gen.split_boundaries(len(generated))
        block_id = (generated[gen.TARGET] != generated[gen.TARGET].shift()).cumsum()
        for boundary in (train_end, val_end):
            assert block_id.iloc[boundary - 1] != block_id.iloc[boundary], (
                f"a session crosses the split boundary at row {boundary}"
            )

    @pytest.mark.parametrize(
        "expected_rows",
        [{"train": 1400, "validation": 300, "test": 300}],
    )
    def test_every_split_holds_every_class_equally(self, generated, expected_rows):
        for name, chunk in split_slices(generated).items():
            counts = chunk[gen.TARGET].value_counts().to_dict()
            assert set(counts) == set(gen.CLASS_LABELS), f"{name} is missing a class"
            assert counts == {label: expected_rows[name] for label in gen.CLASS_LABELS}

    def test_split_sizes_match_the_configured_fractions(self, generated):
        slices = split_slices(generated)
        assert len(slices["train"]) == 4200
        assert len(slices["validation"]) == 900
        assert len(slices["test"]) == 900


# ── Reproducibility ──────────────────────────────────────────────────


class TestReproducibility:
    """Same seed must give the same file, and the CSV must match a fresh build."""

    def test_build_is_deterministic(self):
        first, _ = gen.build()
        second, _ = gen.build()
        pd.testing.assert_frame_equal(first, second)

    def test_committed_csv_matches_a_fresh_build(self, built, generated):
        frame, _ = built
        pd.testing.assert_frame_equal(
            frame.reset_index(drop=True), generated.reset_index(drop=True)
        )

    def test_report_describes_the_layout(self, built):
        _, report = built
        assert report["seed"] == gen.SEED
        assert report["session_length"] == gen.SESSION_LENGTH
        assert report["sessions"] == {"train": 42, "validation": 9, "test": 9}
        assert report["label_blocks"] == 60
        assert report["adjacent_same_label_sessions"] == 0
        assert len(report["source_sha256"]) == 64

    def test_source_file_is_never_modified(self, source, built):
        """Building must not touch the original CSV's contents."""
        _, report = built
        assert report["source_sha256"] == gen.sha256_of(gen.SOURCE_PATH)
        assert len(source) == 6000
