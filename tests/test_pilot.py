"""Consent trail, withdrawal, and weekly coverage for the pilot.

These tests name the breaks that would let simulated or unconsented
sessions into the pilot corpus, or that would mis-count coverage.
"""

import math
from datetime import datetime, timezone

import pytest

from app.config import MODEL2
from app.dashboard.service import DashboardService
from app.database import Database
from app.pilot.consent import ConsentRequired, PilotSourceError
from app.pilot.coverage import coverage_report, main
from app.processing.features import compute_window_features
from app.response import SubjectiveFeedback, analyze_response
from app.sensors.capture import CaptureResult
from app.sensors.parser import RawReading

_EPOCH = datetime(2026, 1, 1, tzinfo=timezone.utc)
_FLOOR = float(MODEL2["min_state_confidence"])
_LABEL = MODEL2["state_labels"][0]


def _reading(time_ms, *, bpm=80.0, gsr_adc=600, az=9.81):
    return RawReading(
        time_ms=time_ms,
        ir=118000,
        bpm=bpm,
        gsr_adc=gsr_adc,
        ax=0.0,
        ay=0.0,
        az=az,
        gx=0.0,
        gy=0.0,
        gz=0.0,
        accel_magnitude=math.sqrt(az * az),
        received_at_utc=_EPOCH,
        session_id="s",
    )


def _window():
    readings = [_reading(1000 + i * 20) for i in range(5)]
    return compute_window_features(readings, window_index=0, baseline_adc=600.0)


def _analysis(*, helped=True, rating=0.8):
    return analyze_response(
        activity_id="box_breathing",
        need="relaxation",
        pre_window=_window(),
        post_window=_window(),
        feedback=SubjectiveFeedback(helped=helped, rating=rating),
        completed=True,
        duration_seconds=60,
    )


class _Device:
    """Stand-in capture that is not the simulator."""

    label = "ESP32 serial (COM6)"
    device = "ESP32-S3"

    def capture(self, *, session_id, window_seconds, device=None, firmware_version=None):
        readings = [_reading(1000 + i * 40, bpm=72.0) for i in range(8)]
        for reading in readings:
            reading.session_id = session_id
        return CaptureResult(
            readings=readings,
            status="ok",
            source_label=self.label,
            device=self.device,
            valid_rows=len(readings),
        )


class _MustNotCapture(_Device):
    """Returns no readings. A pilot refusal must happen before this is used."""

    def capture(self, **kwargs):
        return CaptureResult(readings=[], status="empty", source_label=self.label, device=self.device)


@pytest.fixture
def db(tmp_path):
    database = Database(str(tmp_path / "pilot.db"))
    yield database
    database.close()


@pytest.fixture
def service(db):
    return DashboardService(db)


def test_pilot_start_refuses_without_granted_consent_and_does_not_capture(service, db):
    with pytest.raises(ConsentRequired):
        service.start_session(
            student_id="p-1",
            need="relaxation",
            consent_required=True,
            source=_MustNotCapture(),
        )
    assert db.session_count() == 0
    assert db.consent_status("p-1") is None


def test_pilot_start_records_a_session_after_consent_is_granted(service, db):
    db.set_consent("p-1", "granted")
    started = service.start_session(
        student_id="p-1",
        need="relaxation",
        available_time_seconds=180,
        consent_required=True,
        source=_Device(),
    )
    row = db.get_session(started.session_id)
    assert row["student_id"] == "p-1"
    assert row["need"] == "relaxation"
    assert db.consent_status("p-1") == "granted"


def test_pilot_start_refuses_the_shared_default_id(service, db):
    db.set_consent("student", "granted")
    with pytest.raises(ConsentRequired):
        service.start_session(
            student_id="  student  ",
            need="focus",
            consent_required=True,
            source=_MustNotCapture(),
        )
    assert db.session_count() == 0


def test_pilot_start_refuses_simulator_windows(service, db):
    db.set_consent("p-1", "granted")
    with pytest.raises(PilotSourceError):
        service.start_session(
            student_id="p-1",
            need="relaxation",
            consent_required=True,
            seed=1,
        )
    assert db.session_count() == 0


def _stored_rows(db) -> int:
    total = 0
    for table in (
        "students",
        "sessions",
        "recommendations",
        "feature_windows",
        "activity_responses",
        "personalization_updates",
        "sensor_recordings",
    ):
        total += int(db.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
    return total


def test_simulator_demo_recommends_an_activity_and_stores_nothing(service, db):
    started = service.start_session(
        student_id="demo-1",
        need="relaxation",
        available_time_seconds=180,
        record=False,
        seed=1,
    )
    assert started.activity is not None
    assert started.recorded is False
    assert db.consent_status("demo-1") is None
    assert _stored_rows(db) == 0

    completed = service.finish_session(
        started,
        feedback=SubjectiveFeedback(helped=True, rating=0.8),
        completed=True,
        seed=1,
    )
    assert completed.analysis.subjective.helped is True
    assert completed.response_id is None
    assert db.consent_status("demo-1") is None
    assert _stored_rows(db) == 0


def test_set_consent_rejects_an_unknown_status(db):
    with pytest.raises(ValueError):
        db.set_consent("p-1", "yes")
    assert db.consent_status("p-1") is None


def test_withdraw_deletes_sessions_and_raw_files_and_keeps_the_row(db, tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    other = tmp_path / "other"
    other.mkdir()
    outside = other / "secret.csv"
    outside.write_text("leave-me", encoding="utf-8")

    db.set_consent("p-1", "granted")
    db.set_consent("p-2", "granted")
    db.create_session("sess-1", student_id="p-1", need="relaxation", started_at="2026-01-05T00:00:00+00:00")
    db.create_session("sess-2", student_id="p-2", need="focus", started_at="2026-01-05T00:00:00+00:00")
    db.log_response(_analysis(), session_id="sess-1", student_id="p-1")
    db.log_recording("sess-1", path=str(outside))
    kept = raw / "sess-2.csv"
    kept.write_text("p2", encoding="utf-8")
    own = raw / "sess-1.csv"
    own.write_text("p1", encoding="utf-8")
    errors = raw / "sess-1.errors.csv"
    errors.write_text("err", encoding="utf-8")
    manifest = raw / "sess-1.manifest.json"
    manifest.write_text("{}", encoding="utf-8")

    db.withdraw_student("p-1", raw_root=str(raw))

    assert db.consent_status("p-1") == "withdrawn"
    assert db.get_session("sess-1") is None
    assert db.conn.execute(
        "SELECT COUNT(*) FROM activity_responses WHERE student_id = 'p-1'"
    ).fetchone()[0] == 0
    assert not own.exists()
    assert not errors.exists()
    assert not manifest.exists()
    assert outside.read_text(encoding="utf-8") == "leave-me"
    assert kept.read_text(encoding="utf-8") == "p2"
    assert db.get_session("sess-2") is not None


def test_withdrawn_student_cannot_start_until_consent_is_granted_again(service, db, tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    db.set_consent("p-1", "granted")
    db.withdraw_student("p-1", raw_root=str(raw))
    with pytest.raises(ConsentRequired):
        service.start_session(
            student_id="p-1",
            need="relaxation",
            consent_required=True,
            source=_MustNotCapture(),
        )
    db.set_consent("p-1", "granted")
    started = service.start_session(
        student_id="p-1",
        need="relaxation",
        consent_required=True,
        source=_Device(),
    )
    assert db.get_session(started.session_id) is not None
    assert db.consent_status("p-1") == "granted"


def test_reset_deletes_raw_files_and_the_student_row(db, tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    db.set_consent("p-1", "granted")
    db.create_session("sess-1", student_id="p-1", need="break")
    target = raw / "sess-1.csv"
    target.write_text("gone", encoding="utf-8")
    db.reset_student_history("p-1", raw_root=str(raw))
    assert db.consent_status("p-1") is None
    assert db.session_count() == 0
    assert not target.exists()


def _seed_coverage(db):
    db.set_consent("p-1", "granted")
    db.set_consent("p-2", "granted")
    db.set_consent("p-3", "withdrawn")
    db.upsert_student("p-4")

    def add(session_id, student_id, started_at, *, label=None, confidence=None):
        db.create_session(
            session_id,
            student_id=student_id,
            need="relaxation",
            started_at=started_at,
            state_label=label,
            state_confidence=confidence,
        )

    add("s-usable", "p-1", "2025-12-29T12:00:00+00:00", label=_LABEL, confidence=_FLOOR)
    add("s-low", "p-1", "2026-01-05T12:00:00+00:00", label=_LABEL, confidence=_FLOOR - 0.01)
    add("s-bad-label", "p-1", "2026-01-05T13:00:00+00:00", label="STRESSED", confidence=0.99)
    add("s-open-confidence", "p-1", "2026-01-05T14:00:00+00:00", label=_LABEL, confidence=None)
    add("s-withdrawn", "p-3", "2025-12-29T12:00:00+00:00", label=_LABEL, confidence=0.9)
    add("s-noconsent", "p-4", "2026-01-05T12:00:00+00:00", label=_LABEL, confidence=0.9)
    add("s-undated", "p-1", "not-a-date", label=_LABEL, confidence=0.9)

    db.log_response(_analysis(), session_id="s-usable", student_id="p-1")
    db.log_response(_analysis(helped=False, rating=0.2), session_id="s-low", student_id="p-1")
    db.conn.execute(
        "UPDATE activity_responses SET physiological_reliable = 0 WHERE session_id = 's-low'"
    )
    db.log_response(
        analyze_response(
            activity_id="box_breathing",
            need="relaxation",
            pre_window=_window(),
            post_window=_window(),
            feedback=SubjectiveFeedback(),
            completed=False,
            duration_seconds=10,
        ),
        session_id="s-open-confidence",
        student_id="p-1",
    )
    db.conn.execute(
        """
        UPDATE activity_responses
        SET physiological_reliable = 0, subjective_score = NULL
        WHERE session_id = 's-open-confidence'
        """
    )
    db.conn.commit()


def test_coverage_counts_only_granted_students_and_splits_outcomes(db):
    _seed_coverage(db)
    report = coverage_report(db)

    assert report.consented_students == 2
    assert report.withdrawn_students == 1
    assert report.sessions == 5  # four dated p-1 sessions + the undated one
    assert report.undated_sessions == 1
    assert report.with_subjective == 2
    assert report.with_reliable_physiology == 1
    assert report.with_usable_state == 3  # at floor, open confidence, undated

    by_student = {row.student_id: row.sessions for row in report.students}
    assert by_student == {"p-1": 5, "p-2": 0}


def test_coverage_groups_granted_sessions_by_iso_week(db):
    _seed_coverage(db)
    report = coverage_report(db)
    weeks = {(row.year, row.week): row for row in report.weeks}

    first = weeks[(2026, 1)]
    assert first.sessions == 1
    assert first.students == 1
    assert first.with_subjective == 1
    assert first.with_reliable_physiology == 1
    assert first.with_usable_state == 1

    second = weeks[(2026, 2)]
    assert second.sessions == 3
    assert second.students == 1
    assert second.with_subjective == 1
    assert second.with_reliable_physiology == 0
    assert second.with_usable_state == 1


def test_a_later_response_with_feedback_counts_the_session_once(db):
    db.set_consent("p-1", "granted")
    db.create_session(
        "s-1",
        student_id="p-1",
        need="focus",
        started_at="2026-01-05T12:00:00+00:00",
        state_label=_LABEL,
        state_confidence=_FLOOR,
    )
    empty = analyze_response(
        activity_id="box_breathing",
        need="focus",
        pre_window=_window(),
        post_window=_window(),
        feedback=SubjectiveFeedback(),
        completed=True,
        duration_seconds=30,
    )
    db.log_response(empty, session_id="s-1", student_id="p-1")
    db.conn.execute(
        "UPDATE activity_responses SET physiological_reliable = 0 WHERE session_id = 's-1'"
    )
    db.conn.commit()
    db.log_response(_analysis(), session_id="s-1", student_id="p-1")

    report = coverage_report(db)
    assert report.sessions == 1
    assert report.with_subjective == 1
    assert report.with_reliable_physiology == 1


def test_cli_prints_the_coverage_counts(db, capsys):
    _seed_coverage(db)
    code = main(["--db", db.path])
    assert code == 0
    out = capsys.readouterr().out
    assert "Sessions: 5" in out
    assert "Subjective feedback: 2/5" in out
    assert "Reliable physiology: 1/5" in out
    assert "Usable state: 3/5" in out
    assert "2026-W01" in out
    assert "p-2: 0" in out
