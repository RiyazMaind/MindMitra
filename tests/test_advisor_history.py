"""Tests for the Model 2 shrunk outcome history.

The history feature answers "what helped this student in moments like
this?" for a given (activity, state) or (activity, need) pair.  It uses
the same shrinkage discipline as app.personalization (Phase B): observed
means are shrunk toward a neutral prior so a single session cannot
dominate, and missing feedback never counts as a zero.

See docs/RECOMMENDATION_ENGINE.md.
"""

import pytest

from app.advisor.history import OutcomeHistory, StateOutcome
from app.config import MODEL2


PRIOR = float(MODEL2["prior_score"])
K = float(MODEL2["prior_weight"])


def make_outcome(activity_id="box_breathing", need="relaxation",
                 state="MEDIUM", subjective_score=0.75, completed=True):
    return StateOutcome(
        activity_id=activity_id,
        need=need,
        state=state,
        subjective_score=subjective_score,
        completed=completed,
    )


def test_empty_history_returns_no_score():
    history = OutcomeHistory([])
    assert history.score_for("box_breathing", state="MEDIUM") == (None, 0)
    assert history.score_for("box_breathing", need="relaxation") == (None, 0)


def test_state_and_need_keys_are_tracked_separately():
    history = OutcomeHistory([
        make_outcome(state="MEDIUM", need="focus", subjective_score=1.0),
    ])
    state_score, state_n = history.score_for("box_breathing", state="MEDIUM")
    need_score, need_n = history.score_for("box_breathing", need="focus")
    assert state_n == 1
    assert need_n == 1
    # both are shrunk from the observed 1.0 toward the neutral prior
    assert state_score == pytest.approx((1.0 + K * PRIOR) / (1 + K))
    assert need_score == pytest.approx(state_score)
    # different state / need have no observations yet
    assert history.score_for("box_breathing", state="NORMAL") == (None, 0)
    assert history.score_for("box_breathing", need="relaxation") == (None, 0)


def test_shrinkage_matches_documented_formula():
    scores = [1.0, 0.0]  # mean 0.5, n=2
    history = OutcomeHistory(
        make_outcome(subjective_score=s) for s in scores
    )
    score, n = history.score_for("box_breathing", state="MEDIUM")
    expected = (2 * 0.5 + K * PRIOR) / (2 + K)
    assert n == 2
    assert score == pytest.approx(expected)


def test_outcomes_without_subjective_feedback_are_not_counted():
    history = OutcomeHistory([
        make_outcome(subjective_score=None),
        make_outcome(subjective_score=1.0),
    ])
    score, n = history.score_for("box_breathing", state="MEDIUM")
    assert n == 1
    assert score == pytest.approx((1.0 + K * PRIOR) / (1 + K))


def test_scores_stay_in_unit_interval():
    history = OutcomeHistory(
        make_outcome(subjective_score=s)
        for s in (1.0, 1.0, 1.0, 0.0)
    )
    score, _ = history.score_for("box_breathing", state="MEDIUM")
    assert 0.0 <= score <= 1.0
