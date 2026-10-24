"""End-to-end Model 2 loop with the real trained artifacts.

Wires the actual artifacts in ``model_training/artifacts`` (Model 1
state classifier + Model 2 helpfulness regressor) into
``DashboardService`` and runs a full closed-loop session: capture ->
state estimate -> blended recommendation -> logged state context ->
response -> history available for the next recommendation.

Skipped automatically when the artifacts have not been trained yet.
Everything remains a synthetic-data pipeline validation: the state
labels are sensor-pattern categories, never diagnoses.
"""

import pytest

from app.advisor import load_default_advisor
from app.config import MODEL2
from app.dashboard.service import DashboardService
from app.database import Database
from app.response import SubjectiveFeedback

pytestmark = pytest.mark.skipif(
    any(p is None for p in load_default_advisor()),
    reason="Model 1/Model 2 artifacts not trained yet "
           "(run model_training/generate_interactions_dataset.py and "
           "model_training/train_model2.py)",
)


def test_full_session_with_real_artifacts():
    estimator, predictor = load_default_advisor()
    assert estimator is not None and predictor is not None

    with Database(":memory:") as db:
        service = DashboardService(db, state_estimator=estimator,
                                   model2=predictor)

        # ── session 1: elevated scenario, student says 'relaxation' ─
        started = service.start_session(
            student_id="s-e2e", need="relaxation",
            available_time_seconds=300, pre_scenario="elevated", seed=5,
        )
        assert started.recommendation.recommended is not None
        session = db.get_session(started.session_id)
        # Model 1 classifies the elevated window as some known state
        assert session["state_label"] in MODEL2["state_labels"]
        # state confidence came from the estimator and is recorded
        assert 0.0 < session["state_confidence"] <= 1.0

        if session["state_confidence"] >= MODEL2["min_state_confidence"]:
            # Model 2 actually blended: method + state context logged
            assert started.recommendation.method == MODEL2["engine_version"]
            assert started.recommendation.state == session["state_label"]
            rec = db.conn.execute(
                "SELECT method, state_label FROM recommendations WHERE rank = 1"
            ).fetchone()
            assert rec["method"] == MODEL2["engine_version"]
            assert rec["state_label"] == session["state_label"]
            # the chosen activity still fits the student-selected need
            assert started.activity.suits_need("relaxation")

        completed = service.finish_session(
            started, post_scenario="normal",
            feedback=SubjectiveFeedback(helped=True, rating=1.0), seed=6,
        )
        assert completed.response_id > 0

        # ── session 2: the student's past outcome now feeds history ──
        history = service.advisor_history("s-e2e")
        score, n = history.score_for(
            started.activity_id, state=session["state_label"]
        )
        assert n == 1
        assert score is not None and 0.0 <= score <= 1.0

        second = service.start_session(
            student_id="s-e2e", need="relaxation",
            available_time_seconds=300, pre_scenario="normal", seed=7,
        )
        assert second.recommendation.recommended is not None
        # the loop stays deterministic and explainable
        assert second.recommendation.reason


def test_with_advisor_classmethod_loads_default_artifacts():
    # One-liner used by future UIs / CLIs: DashboardService(db) stays
    # Phase A/B; with_advisor(db) opts into the Model 1 + Model 2 loop.
    with Database(":memory:") as db:
        service = DashboardService.with_advisor(db)
        assert service.state_estimator is not None
        assert service.model2 is not None
        started = service.start_session(
            student_id="s-cli", need="relaxation",
            available_time_seconds=300, pre_scenario="normal", seed=5,
        )
        session = db.get_session(started.session_id)
        assert session["state_label"] in MODEL2["state_labels"]
        assert started.recommendation.method == MODEL2["engine_version"]


def test_stateless_artifacts_still_available_for_other_students():
    # A brand-new student has no history: the predictor must still work
    # (neutral priors), and the loop must not crash.
    estimator, predictor = load_default_advisor()
    with Database(":memory:") as db:
        service = DashboardService(db, state_estimator=estimator,
                                   model2=predictor)
        started = service.start_session(
            student_id="s-new", need="focus", available_time_seconds=180,
            pre_scenario="normal", seed=9,
        )
        assert started.recommendation.recommended is not None
        assert service.advisor_history("s-new").score_for(
            started.activity_id, need="focus"
        ) == (None, 0)
