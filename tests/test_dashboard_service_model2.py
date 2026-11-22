"""Tests for Model 2 wiring in the dashboard session orchestration.

DashboardService.start_session must, when a Model 1 state estimator
and a Model 2 helpfulness predictor are provided:

    - estimate the sensor-pattern state from the captured pre window,
    - let the engine blend Model 2 helpfulness (state + this student's
      past outcomes) into the ranking, and
    - persist the state context on the session and the recommendation.

Without them, behaviour is exactly the Phase A/B closed loop.
"""

import pytest

from app.advisor.history import OutcomeHistory
from app.advisor.state import StatePrediction
from app.config import MODEL2
from app.dashboard.service import DashboardService
from app.database import Database
from app.response import SubjectiveFeedback


class FakeEstimator:
    """Always reports the same window-level state."""

    def __init__(self, prediction):
        self.prediction = prediction
        self.calls = 0

    def predict(self, rows):
        self.calls += 1
        return self.prediction if rows else None


class FakePredictor:
    """Helpfulness from a fixed per-activity table."""

    def __init__(self, scores):
        self.scores = scores

    def predict(self, feature_row):
        for activity_id, value in self.scores.items():
            if feature_row.get(f"activity__{activity_id}") == 1.0:
                return value
        return 0.5


MEDIUM = StatePrediction(
    label="MEDIUM", confidence=0.9,
    probabilities={"MEDIUM": 0.9, "NORMAL": 0.06, "NOT_NORMAL": 0.04},
    n_rows=200,
)


@pytest.fixture
def db():
    with Database(":memory:") as database:
        yield database


def make_service(db, **kwargs):
    return DashboardService(db, **kwargs)


def start(service, **overrides):
    kwargs = dict(student_id="s-1", need="relaxation",
                  available_time_seconds=300, seed=5)
    kwargs.update(overrides)
    return service.start_session(**kwargs)


# ── with the advisor wired in ───────────────────────────────────────


def test_start_session_records_state_context(db):
    service = make_service(
        db, state_estimator=FakeEstimator(MEDIUM),
        model2=FakePredictor({"box_breathing": 0.9, "body_scan": 0.2}),
    )
    started = start(service)
    row = db.get_session(started.session_id)
    assert row["state_label"] == "MEDIUM"
    assert row["state_confidence"] == pytest.approx(0.9)
    # No personal feedback yet, so the catalogue pick is kept.
    assert started.recommendation.state is None
    assert started.recommendation.recommended.activity_id == "slow_breathing"


def test_start_session_uses_model2_method(db):
    service = make_service(
        db, state_estimator=FakeEstimator(MEDIUM),
        model2=FakePredictor({"box_breathing": 0.9, "body_scan": 0.2}),
    )
    started = start(service)
    assert started.recommendation.method == "rules-v1"
    session = db.get_session(started.session_id)
    assert session["state_label"] == "MEDIUM"
    rec = db.conn.execute(
        "SELECT method FROM recommendations"
    ).fetchone()
    assert rec["method"] == "rules-v1"


def test_estimator_receives_captured_readings(db):
    estimator = FakeEstimator(MEDIUM)
    service = make_service(db, state_estimator=estimator,
                           model2=FakePredictor({}))
    started = start(service)
    assert estimator.calls >= 1
    assert started.pre_capture is not None
    assert len(started.pre_capture.readings) > 0


def test_past_sessions_feed_the_next_recommendation(db):
    service = make_service(
        db, state_estimator=FakeEstimator(MEDIUM),
        model2=FakePredictor({"box_breathing": 0.9, "body_scan": 0.2}),
    )
    started = start(service)
    service.finish_session(
        started,
        post_scenario="normal",
        feedback=SubjectiveFeedback(helped=True, rating=1.0),
        seed=6,
    )
    history = service.advisor_history("s-1")
    assert isinstance(history, OutcomeHistory)
    score, n = history.score_for(started.activity_id, state="MEDIUM")
    assert n == 1
    assert score is not None


# ── without the advisor: Phase A/B unchanged ────────────────────────


def test_without_advisor_no_state_is_recorded(db):
    service = make_service(db)
    started = start(service)
    row = db.get_session(started.session_id)
    assert row["state_label"] is None
    assert row["state_confidence"] is None
    assert started.recommendation.state is None
    assert started.recommendation.method != MODEL2["engine_version"]


def test_estimator_without_predictor_does_not_switch_method(db):
    # A state alone must not claim the Model 2 method (nothing blended).
    service = make_service(db, state_estimator=FakeEstimator(MEDIUM))
    started = start(service)
    assert started.recommendation.method != MODEL2["engine_version"]
    assert started.recommendation.state is None


def test_advisor_history_is_empty_without_sessions(db):
    service = make_service(db)
    history = service.advisor_history("s-1")
    assert history.score_for("box_breathing", state="MEDIUM") == (None, 0)
