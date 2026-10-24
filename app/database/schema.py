"""SQLite schema and additive migrations.

The prototype stores structured records (students, sessions,
recommendations, responses, feature windows) in SQLite, while raw sensor
readings remain in the CSV files written by the ingestion layer.  Sensor
recordings are linked by path + metadata rather than duplicated.

Migrations are versioned with SQLite's ``user_version`` pragma and are
strictly additive: tables are created with ``IF NOT EXISTS`` and existing
data is never dropped or reset (docs/DATA_MODEL.md).  Add a new
``Migration`` to the end of :data:`MIGRATIONS` to evolve the schema.

See docs/DATA_MODEL.md.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import List, Optional, Tuple


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    sql: str


_MIGRATION_1 = """
CREATE TABLE IF NOT EXISTS students (
    student_id      TEXT PRIMARY KEY,
    created_at      TEXT NOT NULL,
    consent_status  TEXT
);

CREATE TABLE IF NOT EXISTS sessions (
    session_id                TEXT PRIMARY KEY,
    student_id                TEXT,
    started_at                TEXT NOT NULL,
    ended_at                  TEXT,
    need                      TEXT,
    available_time_seconds    INTEGER,
    context_json              TEXT,
    quality_status            TEXT,
    recommendation_method     TEXT,
    device                    TEXT,
    firmware_version          TEXT,
    contract_version          TEXT,
    notes                     TEXT,
    FOREIGN KEY (student_id) REFERENCES students (student_id)
);

CREATE TABLE IF NOT EXISTS sensor_recordings (
    recording_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id          TEXT NOT NULL,
    path                TEXT NOT NULL,
    contract_version    TEXT,
    sampling_rate_hz    REAL,
    device              TEXT,
    firmware_version    TEXT,
    received_at         TEXT,
    FOREIGN KEY (session_id) REFERENCES sessions (session_id)
);

CREATE TABLE IF NOT EXISTS activities (
    activity_id               TEXT PRIMARY KEY,
    name                      TEXT NOT NULL,
    category                  TEXT NOT NULL,
    default_duration_seconds  INTEGER,
    active                    INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS recommendations (
    recommendation_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id              TEXT,
    student_id              TEXT,
    created_at              TEXT NOT NULL,
    need                    TEXT,
    available_time_seconds  INTEGER,
    activity_id             TEXT,
    score                   REAL,
    rank                    INTEGER,
    reason                  TEXT,
    method                  TEXT,
    quality_status          TEXT,
    accepted                INTEGER,
    accepted_at             TEXT,
    FOREIGN KEY (session_id) REFERENCES sessions (session_id)
);

CREATE TABLE IF NOT EXISTS feature_windows (
    feature_window_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id          TEXT,
    phase               TEXT NOT NULL CHECK (phase IN ('pre', 'post')),
    window_index        INTEGER,
    start_time_ms       INTEGER,
    end_time_ms         INTEGER,
    feature_version     TEXT,
    features_json       TEXT,
    FOREIGN KEY (session_id) REFERENCES sessions (session_id)
);

CREATE TABLE IF NOT EXISTS activity_responses (
    response_id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id                    TEXT,
    recommendation_id             INTEGER,
    student_id                    TEXT,
    activity_id                   TEXT,
    need                          TEXT,
    started_at                    TEXT,
    ended_at                      TEXT,
    duration_seconds              INTEGER,
    completed                     INTEGER,
    subjective_helped             INTEGER,
    subjective_rating             REAL,
    subjective_notes              TEXT,
    subjective_score              REAL,
    physiological_score           REAL,
    physiological_reliable        INTEGER,
    physiological_features_json   TEXT,
    response_method               TEXT,
    created_at                    TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions (session_id),
    FOREIGN KEY (recommendation_id) REFERENCES recommendations (recommendation_id)
);

CREATE TABLE IF NOT EXISTS personalization_updates (
    update_id               INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id              TEXT,
    activity_id             TEXT,
    need                    TEXT,
    response_id             INTEGER,
    observed_subjective     INTEGER,
    observed_physiological  INTEGER,
    created_at              TEXT NOT NULL,
    FOREIGN KEY (response_id) REFERENCES activity_responses (response_id)
);

CREATE INDEX IF NOT EXISTS idx_sessions_student ON sessions (student_id);
CREATE INDEX IF NOT EXISTS idx_recordings_session ON sensor_recordings (session_id);
CREATE INDEX IF NOT EXISTS idx_recommendations_session ON recommendations (session_id);
CREATE INDEX IF NOT EXISTS idx_feature_windows_session ON feature_windows (session_id, phase);
CREATE INDEX IF NOT EXISTS idx_responses_student ON activity_responses (student_id);
CREATE INDEX IF NOT EXISTS idx_responses_activity ON activity_responses (activity_id, need);
"""


_MIGRATION_2 = """
ALTER TABLE sessions ADD COLUMN state_label TEXT;
ALTER TABLE sessions ADD COLUMN state_confidence REAL;
ALTER TABLE recommendations ADD COLUMN state_label TEXT;
"""


MIGRATIONS: Tuple[Migration, ...] = (
    Migration(version=1, name="initial_closed_loop_schema", sql=_MIGRATION_1),
    # Model 2 state context (docs/DATA_MODEL.md): the Model 1
    # sensor-pattern category observed at session start, and the state
    # context a recommendation was made under.  NULL everywhere means
    # "no state was used" — legacy rows are untouched.
    Migration(version=2, name="model2_state_context_columns", sql=_MIGRATION_2),
)


def connect(path: str) -> sqlite3.Connection:
    """Open a SQLite connection with foreign keys enabled."""
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def current_version(conn: sqlite3.Connection) -> int:
    """Return the current schema version stored in ``user_version``."""
    return int(conn.execute("PRAGMA user_version").fetchone()[0])


def pending_migrations(conn: sqlite3.Connection) -> List[Migration]:
    """Return migrations not yet applied to this database."""
    version = current_version(conn)
    return [m for m in MIGRATIONS if m.version > version]


def migrate(conn: sqlite3.Connection) -> int:
    """Apply all pending migrations and return the resulting version.

    Each migration runs in its own transaction so a failure leaves the
    database at a consistent, previously-migrated version.
    """
    for migration in pending_migrations(conn):
        try:
            conn.executescript(migration.sql)
            conn.execute(f"PRAGMA user_version = {int(migration.version)}")
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    return current_version(conn)


def initialize(path: str) -> sqlite3.Connection:
    """Open (creating if needed) a database at ``path`` and migrate it."""
    conn = connect(path)
    migrate(conn)
    return conn
