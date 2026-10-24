"""Tests for the Model 2 advisor feature schema (train/serve parity).

The feature builder in app.advisor.features is the single source of truth
used BOTH by model_training/train_model2.py (training) and by the live
recommendation engine (serving).  These tests pin the schema so training
and serving can never silently drift apart.

See docs/RECOMMENDATION_ENGINE.md.
"""

import pytest

from app.advisor.features import (
    FEATURE_VERSION,
    AdvisorContext,
    build_feature_row,
    feature_names,
)
from app.config import ACTIVITIES, MODEL2, NEEDS


ACTIVITY_IDS = tuple(a["id"] for a in ACTIVITIES)
STATE_LABELS = tuple(MODEL2["state_labels"])


def test_feature_version_is_pinned():
    assert FEATURE_VERSION == "advisor-features-v1"


def test_feature_names_cover_states_needs_activities_and_scalars():
    names = feature_names()
    # one column per state label, need and activity, plus scalar features
    for state in STATE_LABELS:
        assert f"state__{state}" in names
    for need in NEEDS:
        assert f"need__{need}" in names
    for activity_id in ACTIVITY_IDS:
        assert f"activity__{activity_id}" in names
    for scalar in ("time_fraction", "state_hist_score", "state_hist_n",
                   "need_hist_score", "need_hist_n"):
        assert scalar in names
    # deterministic ordering, no duplicates
    assert len(names) == len(set(names))
    assert names == feature_names()


def test_known_state_produces_one_hot_state_and_need():
    row = build_feature_row(
        AdvisorContext(state="MEDIUM", need="focus",
                       available_time_seconds=300),
        activity_id=ACTIVITY_IDS[0],
    )
    assert set(row) == set(feature_names())
    assert row["state__MEDIUM"] == 1.0
    assert sum(row[f"state__{s}"] for s in STATE_LABELS) == 1.0
    assert row["need__focus"] == 1.0
    assert sum(row[f"need__{n}"] for n in NEEDS) == 1.0
    assert row[f"activity__{ACTIVITY_IDS[0]}"] == 1.0
    assert sum(row[f"activity__{a}"] for a in ACTIVITY_IDS) == 1.0


def test_unknown_state_produces_all_zero_state_columns():
    row = build_feature_row(
        AdvisorContext(state=None, need="relaxation",
                       available_time_seconds=None),
        activity_id=ACTIVITY_IDS[1],
    )
    assert sum(row[f"state__{s}"] for s in STATE_LABELS) == 0.0
    # unconstrained time maps to the neutral 0.5 fraction
    assert row["time_fraction"] == 0.5


def test_time_fraction_is_clipped_and_normalized():
    row = build_feature_row(
        AdvisorContext(state="NORMAL", need="break",
                       available_time_seconds=1200),
        activity_id=ACTIVITY_IDS[0],
    )
    assert row["time_fraction"] == 1.0  # 1200s exceeds the 900s cap
    row = build_feature_row(
        AdvisorContext(state="NORMAL", need="break",
                       available_time_seconds=180),
        activity_id=ACTIVITY_IDS[0],
    )
    assert row["time_fraction"] == pytest.approx(0.2)


def test_history_features_are_inserted_when_provided():
    def lookup(activity_id, *, state=None, need=None):
        if state == "MEDIUM":
            return (0.8, 4)      # shrunk score, n observations
        if need == "focus":
            return (0.6, 2)
        return (None, 0)

    row = build_feature_row(
        AdvisorContext(state="MEDIUM", need="focus",
                       available_time_seconds=300),
        activity_id=ACTIVITY_IDS[0],
        history_lookup=lookup,
    )
    assert row["state_hist_score"] == pytest.approx(0.8)
    assert row["state_hist_n"] == pytest.approx(0.2)  # min(4, 20) / 20
    assert row["need_hist_score"] == pytest.approx(0.6)
    assert row["need_hist_n"] == pytest.approx(0.1)


def test_missing_history_falls_back_to_neutral_prior():
    row = build_feature_row(
        AdvisorContext(state="NOT_NORMAL", need="tiredness",
                       available_time_seconds=300),
        activity_id=ACTIVITY_IDS[0],
        history_lookup=lambda activity_id, **kw: (None, 0),
    )
    prior = float(MODEL2["prior_score"])
    assert row["state_hist_score"] == pytest.approx(prior)
    assert row["state_hist_n"] == 0.0
    assert row["need_hist_score"] == pytest.approx(prior)
    assert row["need_hist_n"] == 0.0


def test_no_history_lookup_still_yields_neutral_history_features():
    row = build_feature_row(
        AdvisorContext(state="NORMAL", need="relaxation",
                       available_time_seconds=300),
        activity_id=ACTIVITY_IDS[0],
    )
    assert row["state_hist_score"] == pytest.approx(MODEL2["prior_score"])
    assert row["state_hist_n"] == 0.0


def test_unknown_activity_id_raises():
    with pytest.raises(ValueError):
        build_feature_row(
            AdvisorContext(state="NORMAL", need="relaxation",
                           available_time_seconds=300),
            activity_id="not_in_catalog",
        )
