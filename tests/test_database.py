"""Tests for the SQLite closed-loop data model and migrations."""

import math
from datetime import datetime, timezone

import pytest

from app.activities import default_catalog
from app.database import Database, connect, current_version, migrate
from app.processing.features import compute_window_features
from app.response import SubjectiveFeedback, analyze_response
from app.sensors.parser import RawReading

_EPOCH = datetime(2026, 1, 1, tzinfo=timezone.utc)


def make_reading(time_ms, *, bpm=80.0, gsr_adc=600, az=9.81):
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


def window(*, bpm=80.0, gsr_adc=600, n=5, start=1000):
    readings = [make_reading(start + i * 20, bpm=bpm, gsr_adc=gsr_adc) for i in range(n)]
    return compute_window_features(readings, window_index=0, baseline_adc=600.0)


def make_analysis(activity_id="box_breathing", need="relaxation", helped=True):
    return analyze_response(
        activity_id=activity_id,
        need=need,
        pre_window=window(bpm=80.0, gsr_adc=600),
        post_window=window(bpm=70.0, gsr_adc=540, start=5000),
        feedback=SubjectiveFeedback(helped=helped, rating=0.9),
        completed=True,
        duration_seconds=180,
    )


# ── schema / migrations ──────────────────────────────────────────────


def test_initialize_creates_schema_at_latest_version(tmp_path):
    db = Database(str(tmp_path / "mm.db"))
    assert current_version(db.conn) >= 1
    tables = {
        row[0]
        for row in db.conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    for table in (
        "students",
        "sessions",
        "sensor_recordings",
        "activities",
        "recommendations",
        "feature_windows",
        "activity_responses",
        "personalization_updates",
    ):
        assert table in tables
    db.close()


def test_migrate_is_idempotent_and_preserves_data(tmp_path):
    path = str(tmp_path / "mm.db")
    db = Database(path)
    db.upsert_student("s-1")
    version = current_version(db.conn)

    again = migrate(db.conn)
    assert again == version
    assert db.conn.execute("SELECT COUNT(*) FROM students").fetchone()[0] == 1
    db.close()


def test_connect_does_not_create_schema_until_migrated(tmp_path):
    path = str(tmp_path / "mm.db")
    conn = connect(path)
    assert current_version(conn) == 0
    conn.close()


# ── students / sessions ──────────────────────────────────────────────


def test_session_logging_round_trip(tmp_path):
    db = Database(str(tmp_path / "mm.db"))
    db.create_session(
        "sess-1",
        student_id="s-1",
        need="relaxation",
        available_time_seconds=180,
        context={"time_of_day": "evening"},
        quality_status="good",
        recommendation_method="rules-v1",
        device="ESP32-S3",
    )
    db.end_session("sess-1")
    row = db.get_session("sess-1")
    assert row["student_id"] == "s-1"
    assert row["need"] == "relaxation"
    assert row["available_time_seconds"] == 180
    assert row["ended_at"] is not None
    assert db.session_count() == 1
    db.close()


def test_recording_links_raw_csv_without_duplicating_readings(tmp_path):
    db = Database(str(tmp_path / "mm.db"))
    db.create_session("sess-1", student_id="s-1")
    rec_id = db.log_recording(
        "sess-1",
        path="data/raw/sess-1.csv",
        contract_version="esp32-11field-v1",
        sampling_rate_hz=50.0,
        device="ESP32-S3",
    )
    assert rec_id > 0
    row = db.conn.execute("SELECT * FROM sensor_recordings").fetchone()
    assert row["path"] == "data/raw/sess-1.csv"
    assert row["sampling_rate_hz"] == 50.0
    db.close()


def test_seed_activities_is_idempotent(tmp_path):
    db = Database(str(tmp_path / "mm.db"))
    count = db.seed_activities(default_catalog())
    assert count > 0
    db.seed_activities(default_catalog())
    stored = db.conn.execute("SELECT COUNT(*) FROM activities").fetchone()[0]
    assert stored == count
    db.close()


# ── recommendations / responses / personalization ────────────────────


def test_log_recommendation(tmp_path):
    db = Database(str(tmp_path / "mm.db"))
    rec_id = db.log_recommendation(
        session_id=None,
        student_id="s-1",
        need="relaxation",
        available_time_seconds=180,
        activity_id="box_breathing",
        score=0.9,
        reason="Suited to your selected need.",
        method="rules-v1",
        quality_status="good",
        accepted=True,
    )
    assert rec_id > 0
    row = db.conn.execute("SELECT * FROM recommendations").fetchone()
    assert row["activity_id"] == "box_breathing"
    assert row["accepted"] == 1
    db.close()


def test_log_feature_windows(tmp_path):
    db = Database(str(tmp_path / "mm.db"))
    db.create_session("sess-1", student_id="s-1")
    wid = db.log_feature_window(session_id="sess-1", phase="pre", window_features=window())
    assert wid > 0
    row = db.conn.execute("SELECT * FROM feature_windows").fetchone()
    assert row["phase"] == "pre"
    assert "hr_median_bpm" in row["features_json"]
    db.close()


def test_response_separates_subjective_and_physiological(tmp_path):
    db = Database(str(tmp_path / "mm.db"))
    db.create_session("sess-1", student_id="s-1", need="relaxation")
    db.log_response(make_analysis(), session_id="sess-1", student_id="s-1")
    row = db.conn.execute("SELECT * FROM activity_responses").fetchone()
    assert row["subjective_helped"] == 1
    assert row["subjective_score"] == pytest.approx(0.95)
    assert row["physiological_reliable"] == 1
    assert row["physiological_score"] is not None
    db.close()


def test_response_records_personalization_update(tmp_path):
    db = Database(str(tmp_path / "mm.db"))
    db.create_session("sess-1", student_id="s-1", need="relaxation")
    db.log_response(make_analysis(), session_id="sess-1", student_id="s-1")
    update = db.conn.execute("SELECT * FROM personalization_updates").fetchone()
    assert update["student_id"] == "s-1"
    assert update["observed_subjective"] == 1
    assert update["observed_physiological"] == 1
    db.close()


def test_load_profile_from_stored_outcomes(tmp_path):
    db = Database(str(tmp_path / "mm.db"))
    db.create_session("sess-1", student_id="s-1", need="relaxation")
    db.log_response(make_analysis(helped=True), session_id="sess-1", student_id="s-1")
    db.log_response(make_analysis(helped=True), session_id="sess-1", student_id="s-1")

    outcomes = db.load_outcomes("s-1")
    assert len(outcomes) == 2
    assert outcomes[0].activity_id == "box_breathing"

    profile = db.load_profile("s-1")
    score = profile.personalized_score("box_breathing", "relaxation")
    assert score is not None
    assert 0.0 <= score <= 1.0
    db.close()


def test_recent_responses_returns_latest_first(tmp_path):
    db = Database(str(tmp_path / "mm.db"))
    db.create_session("sess-1", student_id="s-1", need="relaxation")
    db.log_response(make_analysis(activity_id="a1"), session_id="sess-1", student_id="s-1")
    db.log_response(make_analysis(activity_id="a2"), session_id="sess-1", student_id="s-1")
    rows = db.recent_responses("s-1")
    assert rows[0]["activity_id"] == "a2"
    db.close()


def test_activity_use_counts_groups_by_activity_for_one_student(tmp_path):
    db = Database(str(tmp_path / "mm.db"))
    db.create_session("sess-1", student_id="s-1", need="relaxation")
    db.log_response(make_analysis(activity_id="box_breathing"), session_id="sess-1", student_id="s-1")
    db.log_response(make_analysis(activity_id="box_breathing"), session_id="sess-1", student_id="s-1")
    db.log_response(make_analysis(activity_id="eye_rest"), session_id="sess-1", student_id="s-1")
    db.log_response(make_analysis(activity_id="box_breathing"), session_id="sess-1", student_id="s-2")

    assert db.activity_use_counts("s-1") == {"box_breathing": 2, "eye_rest": 1}
    assert db.activity_use_counts("s-2") == {"box_breathing": 1}
    assert db.activity_use_counts("nobody") == {}
    db.close()
