"""Tests for the dashboard's closed-loop session orchestration service."""

import sys

import pytest

from app.dashboard.service import DashboardService
from app.database import Database
from app.response import SubjectiveFeedback


@pytest.fixture
def db(tmp_path):
    database = Database(str(tmp_path / "mindmitra.db"))
    yield database
    database.close()


@pytest.fixture
def service(db):
    return DashboardService(db)


def _start(service, **kwargs):
    kwargs.setdefault("student_id", "s-1")
    kwargs.setdefault("need", "relaxation")
    kwargs.setdefault("available_time_seconds", 180)
    kwargs.setdefault("pre_scenario", "elevated")
    kwargs.setdefault("seed", 42)
    return service.start_session(**kwargs)


def test_start_session_logs_session_and_recommendation(service, db):
    started = _start(service)
    assert started.session_id
    assert db.get_session(started.session_id) is not None
    assert started.recommendation_id is not None
    row = db.conn.execute("SELECT * FROM recommendations").fetchone()
    assert row["accepted"] == 1
    assert row["activity_id"] == started.activity.activity_id


def test_start_session_recommends_activity_suited_to_need(service):
    started = _start(service, need="focus")
    assert started.activity is not None
    assert started.activity.suits_need("focus")


def test_start_session_never_recommends_an_excluded_activity(service):
    first = _start(service)
    excluded = first.activity.activity_id
    second = _start(service, exclude=[excluded])
    assert second.activity is not None
    assert second.activity.activity_id != excluded
    assert second.activity.suits_need("relaxation")


def test_start_session_logs_alternatives(service, db):
    started = _start(service)
    ranks = [
        row["rank"]
        for row in db.conn.execute(
            "SELECT rank FROM recommendations ORDER BY rank"
        ).fetchall()
    ]
    assert ranks[0] == 1
    assert all(r >= 1 for r in ranks)


def test_start_session_records_pre_window_quality(service):
    started = _start(service, pre_scenario="motion_artifact")
    assert started.quality_status == "poor"
    assert started.quality_status in ("good", "poor")


def test_discard_session_leaves_nothing_in_the_database(service, db):
    started = _start(service)
    assert db.get_session(started.session_id) is not None

    service.discard_session(started)

    assert db.get_session(started.session_id) is None
    assert db.session_count() == 0
    for table in ("recommendations", "feature_windows", "activity_responses"):
        count = db.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        assert count == 0, table
    assert db.activity_use_counts("s-1") == {}


def test_discard_session_does_not_capture_another_window(service, db, monkeypatch):
    """Cancelling is not a reading: the wrist is never read again."""
    started = _start(service)

    def _no_capture(*args, **kwargs):
        raise AssertionError("a cancelled session must not capture a post window")

    monkeypatch.setattr(service, "_capture", _no_capture)
    service.discard_session(started)
    assert db.get_session(started.session_id) is None


def test_discard_session_of_a_demo_start_is_a_no_op(service, db):
    started = _start(service, record=False)
    service.discard_session(started)
    assert db.session_count() == 0
    assert db.conn.execute("SELECT COUNT(*) FROM recommendations").fetchone()[0] == 0


def test_finish_session_logs_windows_and_response(service, db):
    started = _start(service)
    completed = service.finish_session(
        started,
        post_scenario="relaxation",
        feedback=SubjectiveFeedback(helped=True, rating=0.8),
        completed=True,
        seed=42,
    )
    assert completed.response_id > 0
    phases = {
        row["phase"]
        for row in db.conn.execute(
            "SELECT phase FROM feature_windows WHERE session_id = ?",
            (started.session_id,),
        ).fetchall()
    }
    assert phases == {"pre", "post"}
    response = db.conn.execute(
        "SELECT * FROM activity_responses WHERE response_id = ?",
        (completed.response_id,),
    ).fetchone()
    assert response["activity_id"] == started.activity.activity_id
    assert db.get_session(started.session_id)["ended_at"] is not None


def test_finish_session_keeps_subjective_and_physiological_separate(service, db):
    started = _start(service, need="relaxation")
    completed = service.finish_session(
        started,
        post_scenario="relaxation",
        feedback=SubjectiveFeedback(helped=True, rating=1.0),
        seed=42,
    )
    response = db.conn.execute(
        "SELECT * FROM activity_responses WHERE response_id = ?",
        (completed.response_id,),
    ).fetchone()
    assert response["subjective_helped"] == 1
    assert response["subjective_score"] == pytest.approx(1.0)
    assert response["physiological_reliable"] in (0, 1)
    assert completed.analysis.subjective.helped is True


def test_finish_session_persists_personalization_update(service, db):
    started = _start(service)
    service.finish_session(
        started, feedback=SubjectiveFeedback(helped=True, rating=0.9), seed=42
    )
    update = db.conn.execute("SELECT * FROM personalization_updates").fetchone()
    assert update["student_id"] == "s-1"
    assert update["observed_subjective"] == 1


def test_repeated_sessions_produce_personalized_score(service):
    started = _start(service)
    service.finish_session(
        started, feedback=SubjectiveFeedback(helped=True, rating=0.9), seed=42
    )
    started2 = _start(service)
    completed = service.finish_session(
        started2, feedback=SubjectiveFeedback(helped=True, rating=0.9), seed=42
    )
    assert completed.personalization_score is not None
    assert 0.0 <= completed.personalization_score <= 1.0
    method = completed.started.recommendation.method
    assert "personalized" in method


def test_missing_physiological_data_is_not_treated_as_zero(service):
    started = _start(service, window_seconds=0.02, sampling_rate_hz=50)
    completed = service.finish_session(
        started,
        post_scenario="relaxation",
        window_seconds=0.02,
        sampling_rate_hz=50,
        feedback=SubjectiveFeedback(helped=True, rating=0.5),
        seed=42,
    )
    assert completed.analysis.physiological.reliable is False
    assert completed.analysis.physiological.score is None
    assert completed.analysis.subjective_score is not None
    assert completed.analysis.physiological.hr_median_delta is None


def test_history_returns_recorded_sessions(service):
    started = _start(service)
    service.finish_session(
        started, feedback=SubjectiveFeedback(helped=True, rating=0.5), seed=42
    )
    rows = service.history("s-1")
    assert len(rows) == 1
    assert rows[0]["activity_id"] == started.activity.activity_id


def test_preferences_influence_recommendation(service):
    started = _start(service, preferences=["box_breathing"])
    assert started.recommendation.recommended.activity_id == "box_breathing"


def test_session_is_anonymous_and_uses_student_id(service, db):
    started = _start(service, student_id="student-42")
    row = db.get_session(started.session_id)
    assert row["student_id"] == "student-42"


def test_dashboard_package_is_ui_free():
    import app.dashboard

    assert app.dashboard.DashboardService is DashboardService
    assert "streamlit" not in sys.modules


# ── capture source injection ─────────────────────────────────────────

VALID_LINE = "1000,118000,70,500,0,0,9.81,0,0,0,9.81"


class _FakeSerial:
    def __init__(self, lines):
        self._lines = list(lines)
        self.closed = False

    def readline(self):
        return self._lines.pop(0) if self._lines else b""

    def close(self):
        self.closed = True


def _serial_source():
    from app.sensors.capture import SerialCapture

    return SerialCapture(
        "COM_TEST",
        sampling_rate_hz=10,
        serial_factory=lambda **kw: _FakeSerial([VALID_LINE + "\n"] * 200),
    )


def test_start_session_uses_injected_serial_source(service, db):
    started = _start(service, source=_serial_source(), window_seconds=1.0)
    assert started.pre_capture.ok
    assert started.pre_capture.device == "ESP32-S3"
    assert started.source_label.startswith("ESP32 serial")
    assert db.get_session(started.session_id)["device"] == "ESP32-S3"


def test_finish_session_uses_injected_serial_source(service):
    started = _start(service, source=_serial_source(), window_seconds=1.0)
    completed = service.finish_session(
        started,
        source=_serial_source(),
        window_seconds=1.0,
        feedback=SubjectiveFeedback(helped=True, rating=0.5),
    )
    assert completed.post_capture.ok
    assert completed.post_window.meta.n_total > 0


def test_session_with_empty_source_raises_capture_error(service):
    from app.sensors.capture import (
        STATUS_EMPTY,
        CaptureError,
        CaptureResult,
        CaptureSource,
    )

    class EmptySource(CaptureSource):
        label = "empty"

        def capture(self, *, session_id, window_seconds, **kwargs):
            return CaptureResult(status=STATUS_EMPTY, source_label=self.label)

    with pytest.raises(CaptureError):
        _start(service, source=EmptySource())
