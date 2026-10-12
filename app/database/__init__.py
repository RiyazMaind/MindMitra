"""MindMitra - Database module.

SQLite persistence for the closed-loop wellbeing records: anonymous
students, sessions, sensor-recording links, recommendations, pre/post
feature windows, and separated subjective/physiological responses.

Schema changes are additive and versioned with SQLite's ``user_version``
pragma; existing data is never dropped or reset (docs/DATA_MODEL.md).

    from app.database import Database

    with Database("data/mindmitra.db") as db:
        db.upsert_student("student-1")
        db.create_session("sess-1", student_id="student-1", need="relaxation")
"""

from app.database.repository import Database
from app.database.schema import (
    MIGRATIONS,
    Migration,
    connect,
    current_version,
    initialize,
    migrate,
    pending_migrations,
)

__all__ = [
    "Database",
    "MIGRATIONS",
    "Migration",
    "connect",
    "current_version",
    "initialize",
    "migrate",
    "pending_migrations",
]
