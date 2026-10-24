"""Tests for the Model 2 state-context columns (schema migration v2).

Migration 2 is strictly additive (docs/DATA_MODEL.md):

    - ``sessions.state_label`` / ``sessions.state_confidence`` record
      the Model 1 sensor-pattern category observed at session start;
    - ``recommendations.state_label`` records the state context a
      recommendation was made under (NULL when none was used);
    - a pre-existing migration-1 database keeps every old row, with
      NULL in the new columns.

The state is a sensor-pattern category used only as Model 2 context;
it is never a diagnosis (docs/RECOMMENDATION_ENGINE.md).
"""

import math
from datetime import datetime, timezone

import pytest

from app.advisor.history import StateOutcome
from app.database import Database, connect, current_version, migrate
from app.database.schema import MIGRATIONS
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
        feedback=SubjectiveFeedback(helped=helped, rating=0.9 if helped else 0.2),
    )


def table_columns(conn, table):
    return [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]


# ── migration ───────────────────────────────────────────────────────


def test_fresh_database_is_at_migration_2(tmp_path):
    db = Database(str(tmp_path / "fresh.db"))
    assert current_version(db.conn) == len(MIGRATIONS) == 2
    assert "state_label" in table_columns(db.conn, "sessions")
    assert "state_confidence" in table_columns(db.conn, "sessions")
    assert "state_label" in table_columns(db.conn, "recommendations")


def test_migration_1_database_upgrades_additively(tmp_path):
    path = str(tmp_path / "old.db")
    conn = connect(path)
    # Build a migration-1-only database with one legacy session row.
    conn.executescript(MIGRATIONS[0].sql)
    conn.execute("PRAGMA user_version = 1")
    conn.execute(
        "INSERT INTO students (student_id, created_at) VALUES "
        "('s-legacy', '2026-01-01T00:00:00+00:00')"
    )
    conn.execute(
        "INSERT INTO sessions (session_id, student_id, started_at, need) "
        "VALUES ('legacy', 's-legacy', '2026-01-01T00:00:00+00:00', 'focus')"
    )
    conn.commit()

    assert migrate(conn) == 2
    row = conn.execute(
        "SELECT need, state_label, state_confidence FROM sessions "
        "WHERE session_id = 'legacy'"
    ).fetchone()
    assert row["need"] == "focus"        # old data untouched
    assert row["state_label"] is None    # new columns NULL for old rows
    assert row["state_confidence"] is None
    conn.close()


# ── writing state context ───────────────────────────────────────────


def test_create_session_stores_state_context(tmp_path):
    with Database(str(tmp_path / "db.sqlite")) as db:
        db.create_session(
            "sess-1", student_id="s-1", need="relaxation",
            state_label="MEDIUM", state_confidence=0.83,
        )
        row = db.get_session("sess-1")
        assert row["state_label"] == "MEDIUM"
        assert row["state_confidence"] == pytest.approx(0.83)


def test_session_state_is_optional(tmp_path):
    with Database(str(tmp_path / "db.sqlite")) as db:
        db.create_session("sess-1", student_id="s-1", need="relaxation")
        row = db.get_session("sess-1")
        assert row["state_label"] is None
        assert row["state_confidence"] is None


def test_log_recommendation_stores_state_label(tmp_path):
    with Database(str(tmp_path / "db.sqlite")) as db:
        db.create_session("sess-1", student_id="s-1", need="relaxation",
                          state_label="NORMAL", state_confidence=0.7)
        db.log_recommendation(
            session_id="sess-1", student_id="s-1", need="relaxation",
            available_time_seconds=300, activity_id="box_breathing",
            score=0.8, method="rules-model2blend-v1",
            state_label="NORMAL",
        )
        row = db.conn.execute(
            "SELECT state_label, method FROM recommendations"
        ).fetchone()
        assert row["state_label"] == "NORMAL"
        assert row["method"] == "rules-model2blend-v1"


# ── reading state outcomes for Model 2 history ──────────────────────


def test_load_state_outcomes_joins_session_state(tmp_path):
    with Database(str(tmp_path / "db.sqlite")) as db:
        db.create_session("sess-1", student_id="s-1", need="relaxation",
                          state_label="MEDIUM", state_confidence=0.9)
        db.log_response(
            make_analysis(activity_id="box_breathing", need="relaxation"),
            session_id="sess-1", student_id="s-1",
        )
        outcomes = db.load_state_outcomes("s-1")
        assert len(outcomes) == 1
        outcome = outcomes[0]
        assert isinstance(outcome, StateOutcome)
        assert outcome.activity_id == "box_breathing"
        assert outcome.need == "relaxation"
        assert outcome.state == "MEDIUM"
        assert outcome.subjective_score is not None


def test_load_state_outcomes_handles_sessions_without_state(tmp_path):
    with Database(str(tmp_path / "db.sqlite")) as db:
        db.create_session("sess-1", student_id="s-1", need="focus")
        db.log_response(
            make_analysis(activity_id="quiet_pause", need="focus"),
            session_id="sess-1", student_id="s-1",
        )
        outcomes = db.load_state_outcomes("s-1")
        assert len(outcomes) == 1
        assert outcomes[0].state is None  # counted under need only


def test_load_state_outcomes_is_empty_for_new_student(tmp_path):
    with Database(str(tmp_path / "db.sqlite")) as db:
        assert db.load_state_outcomes("nobody") == []
