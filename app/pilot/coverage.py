"""Weekly coverage counts for consented pilot sessions.

The report reads the existing schema. It counts a session only when the
student's consent status is ``granted``. Subjective feedback, reliable
physiology, and a usable sensor-pattern state are counted separately:
a state is usable on the same rule the recommender uses (an allowed
label, and a confidence that is missing or at least
``MODEL2["min_state_confidence"]``).
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime
from typing import Dict, Optional, Sequence, Tuple

from app.config import DATABASE_PATH, MODEL2
from app.database import Database
from app.pilot.consent import CONSENT_GRANTED, CONSENT_WITHDRAWN


@dataclass(frozen=True)
class StudentCoverage:
    student_id: str
    sessions: int


@dataclass(frozen=True)
class WeekCoverage:
    year: int
    week: int
    sessions: int
    students: int
    with_subjective: int
    with_reliable_physiology: int
    with_usable_state: int


@dataclass(frozen=True)
class PilotCoverage:
    consented_students: int
    withdrawn_students: int
    sessions: int
    undated_sessions: int
    with_subjective: int
    with_reliable_physiology: int
    with_usable_state: int
    students: Tuple[StudentCoverage, ...]
    weeks: Tuple[WeekCoverage, ...]


def _usable_state(label: Optional[str], confidence: Optional[float]) -> bool:
    if label not in MODEL2["state_labels"]:
        return False
    if confidence is None:
        return True
    return float(confidence) >= float(MODEL2["min_state_confidence"])


def _started_at(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def coverage_report(db: Database) -> PilotCoverage:
    """Count pilot coverage from sessions already stored in ``db``."""
    granted = [
        row["student_id"]
        for row in db.conn.execute(
            """
            SELECT student_id FROM students
            WHERE consent_status = ?
            ORDER BY student_id
            """,
            (CONSENT_GRANTED,),
        ).fetchall()
    ]
    withdrawn = int(
        db.conn.execute(
            "SELECT COUNT(*) FROM students WHERE consent_status = ?",
            (CONSENT_WITHDRAWN,),
        ).fetchone()[0]
    )
    rows = db.conn.execute(
        """
        SELECT s.student_id, s.session_id, s.started_at,
               s.state_label, s.state_confidence,
               r.subjective_score, r.physiological_reliable
        FROM sessions AS s
        JOIN students AS st
          ON st.student_id = s.student_id
         AND st.consent_status = ?
        LEFT JOIN activity_responses AS r ON r.session_id = s.session_id
        """,
        (CONSENT_GRANTED,),
    ).fetchall()

    sessions: Dict[str, dict] = {}
    for row in rows:
        slot = sessions.get(row["session_id"])
        if slot is None:
            slot = {
                "student_id": row["student_id"],
                "started_at": _started_at(row["started_at"]),
                "usable": _usable_state(row["state_label"], row["state_confidence"]),
                "subjective": False,
                "physiology": False,
            }
            sessions[row["session_id"]] = slot
        if row["subjective_score"] is not None:
            slot["subjective"] = True
        if row["physiological_reliable"] == 1:
            slot["physiology"] = True

    per_student = {student_id: 0 for student_id in granted}
    weeks: Dict[Tuple[int, int], dict] = {}
    undated = 0
    with_subjective = 0
    with_physiology = 0
    with_usable = 0
    for slot in sessions.values():
        student_id = slot["student_id"]
        per_student[student_id] = per_student.get(student_id, 0) + 1
        if slot["subjective"]:
            with_subjective += 1
        if slot["physiology"]:
            with_physiology += 1
        if slot["usable"]:
            with_usable += 1
        started = slot["started_at"]
        if started is None:
            undated += 1
            continue
        iso = started.isocalendar()
        key = (iso.year, iso.week)
        bucket = weeks.get(key)
        if bucket is None:
            bucket = {
                "sessions": 0,
                "students": set(),
                "subjective": 0,
                "physiology": 0,
                "usable": 0,
            }
            weeks[key] = bucket
        bucket["sessions"] += 1
        bucket["students"].add(student_id)
        bucket["subjective"] += int(slot["subjective"])
        bucket["physiology"] += int(slot["physiology"])
        bucket["usable"] += int(slot["usable"])

    week_rows = tuple(
        WeekCoverage(
            year=year,
            week=week,
            sessions=bucket["sessions"],
            students=len(bucket["students"]),
            with_subjective=bucket["subjective"],
            with_reliable_physiology=bucket["physiology"],
            with_usable_state=bucket["usable"],
        )
        for (year, week), bucket in sorted(weeks.items())
    )
    return PilotCoverage(
        consented_students=len(granted),
        withdrawn_students=withdrawn,
        sessions=len(sessions),
        undated_sessions=undated,
        with_subjective=with_subjective,
        with_reliable_physiology=with_physiology,
        with_usable_state=with_usable,
        students=tuple(
            StudentCoverage(student_id=student_id, sessions=count)
            for student_id, count in per_student.items()
        ),
        weeks=week_rows,
    )


def format_coverage(report: PilotCoverage) -> str:
    """Plain-text coverage report for the weekly check."""
    lines = [
        "Pilot coverage",
        f"Consented students: {report.consented_students}",
        f"Withdrawn students: {report.withdrawn_students}",
        f"Sessions: {report.sessions}",
        f"Subjective feedback: {report.with_subjective}/{report.sessions}",
        f"Reliable physiology: {report.with_reliable_physiology}/{report.sessions}",
        f"Usable state: {report.with_usable_state}/{report.sessions}",
        "Sessions per student",
    ]
    for row in report.students:
        lines.append(f"{row.student_id}: {row.sessions}")
    lines.append("By ISO week")
    for row in report.weeks:
        lines.append(
            f"{row.year}-W{row.week:02d}: sessions {row.sessions}, "
            f"students {row.students}, "
            f"subjective {row.with_subjective}/{row.sessions}, "
            f"physiology {row.with_reliable_physiology}/{row.sessions}, "
            f"usable state {row.with_usable_state}/{row.sessions}"
        )
    return "\n".join(lines) + "\n"


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Print consented-pilot coverage counts.")
    parser.add_argument("--db", default=DATABASE_PATH, help="Path to the SQLite database.")
    args = parser.parse_args(list(argv) if argv is not None else None)
    with Database(args.db) as db:
        print(format_coverage(coverage_report(db)), end="")
    return 0
