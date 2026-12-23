"""Persistence for the closed-loop wellbeing records.

``Database`` wraps a SQLite connection and logs one student session:
the student (anonymous), the session and its context, the recommended and
performed activity, pre/post feature windows, the subjective and
physiological response, and the personalization update derived from it.

Raw sensor readings are *not* duplicated here; ``log_recording`` links a
session to the raw CSV written by ``app.sensors`` (path + metadata only).

See docs/DATA_MODEL.md.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from app.advisor.history import StateOutcome
from app.database.schema import initialize
from app.personalization import ActivityOutcome, PersonalizationProfile
from app.pilot.consent import CONSENT_STATUSES, CONSENT_WITHDRAWN
from app.pilot.files import unlink_pilot_files
from app.response import ResponseAnalysis


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _bool_to_int(value: Optional[bool]) -> Optional[int]:
    return None if value is None else (1 if value else 0)


def _json_object(raw) -> dict:
    if not raw:
        return {}
    try:
        loaded = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return {}
    return loaded if isinstance(loaded, dict) else {}


class Database:
    """Thin, explicit repository over the MindMitra SQLite schema."""

    def __init__(self, path: str = ":memory:", conn: Optional[sqlite3.Connection] = None):
        self.path = path
        self.conn = conn if conn is not None else initialize(path)

    # ── lifecycle ────────────────────────────────────────────────────

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "Database":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    # ── students ─────────────────────────────────────────────────────

    def set_consent(self, student_id: str, status: str) -> None:
        """Record ``granted`` or ``withdrawn`` for a pseudonymous student.

        ``withdrawn`` here is only the status. Deleting that student's
        sessions is :meth:`withdraw_student`.
        """
        if status not in CONSENT_STATUSES:
            raise ValueError(f"Unknown consent status: {status!r}")
        self.upsert_student(student_id, consent_status=status)

    def consent_status(self, student_id: str) -> Optional[str]:
        row = self.conn.execute(
            "SELECT consent_status FROM students WHERE student_id = ?",
            (student_id,),
        ).fetchone()
        if row is None:
            return None
        return row["consent_status"]

    def withdraw_student(self, student_id: str, *, raw_root: Optional[str] = None) -> None:
        """Delete this student's sessions and raw files; keep a withdrawn row.

        The row keeps the pseudonymous id and ``consent_status =
        withdrawn`` so the consent trail still shows that they left.
        Their sessions, responses, and raw files are removed.
        """
        self._forget_student(student_id, raw_root=raw_root, keep_student=True)
        self.set_consent(student_id, CONSENT_WITHDRAWN)

    def upsert_student(
        self, student_id: str, *, consent_status: Optional[str] = None
    ) -> None:
        """Insert an anonymous student if not already present."""
        self.conn.execute(
            """
            INSERT INTO students (student_id, created_at, consent_status)
            VALUES (?, ?, ?)
            ON CONFLICT (student_id) DO UPDATE SET
                consent_status = COALESCE(excluded.consent_status,
                                          students.consent_status)
            """,
            (student_id, _utc_now(), consent_status),
        )
        self.conn.commit()

    def list_student_ids(self) -> List[str]:
        """Saved anonymous ids, in alphabetical order."""
        rows = self.conn.execute(
            """
            SELECT student_id FROM students
            WHERE student_id IS NOT NULL AND student_id != ''
            ORDER BY student_id
            """
        ).fetchall()
        return [row[0] for row in rows]

    def export_student_data_csv(self, student_id: str) -> str:
        """Export this student's data as CSV (sessions and responses)."""
        import csv
        import io

        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(
            [
                "type",
                "student_id",
                "session_id",
                "activity_id",
                "need",
                "started_at",
                "ended_at",
                "duration_seconds",
                "completed",
                "subjective_helped",
                "subjective_rating",
                "subjective_score",
                "physiological_reliable",
                "physiological_score",
                "recommendation_method",
                "state_label",
                "state_confidence",
            ]
        )
        sessions = self.conn.execute(
            """
            SELECT s.session_id, s.need, s.started_at, s.ended_at,
                   s.recommendation_method, s.state_label, s.state_confidence
            FROM sessions s
            WHERE s.student_id = ?
            ORDER BY s.started_at
            """,
            (student_id,),
        ).fetchall()
        for row in sessions:
            writer.writerow(
                [
                    "session",
                    student_id,
                    row["session_id"],
                    "",
                    row["need"] or "",
                    row["started_at"] or "",
                    row["ended_at"] or "",
                    "",
                    "",
                    "",
                    "",
                    "",
                    "",
                    "",
                    row["recommendation_method"] or "",
                    row["state_label"] or "",
                    row["state_confidence"] if row["state_confidence"] is not None else "",
                ]
            )
        responses = self.conn.execute(
            """
            SELECT r.session_id, r.activity_id, r.need, r.started_at, r.ended_at,
                   r.duration_seconds, r.completed, r.subjective_helped,
                   r.subjective_rating, r.subjective_score,
                   r.physiological_reliable, r.physiological_score,
                   s.recommendation_method, s.state_label, s.state_confidence
            FROM activity_responses r
            LEFT JOIN sessions s ON s.session_id = r.session_id
            WHERE r.student_id = ?
            ORDER BY r.response_id
            """,
            (student_id,),
        ).fetchall()
        for row in responses:
            writer.writerow(
                [
                    "response",
                    student_id,
                    row["session_id"] or "",
                    row["activity_id"] or "",
                    row["need"] or "",
                    row["started_at"] or "",
                    row["ended_at"] or "",
                    row["duration_seconds"] if row["duration_seconds"] is not None else "",
                    int(row["completed"]) if row["completed"] is not None else "",
                    row["subjective_helped"] if row["subjective_helped"] is not None else "",
                    row["subjective_rating"] if row["subjective_rating"] is not None else "",
                    row["subjective_score"] if row["subjective_score"] is not None else "",
                    int(row["physiological_reliable"]) if row["physiological_reliable"] is not None else "",
                    row["physiological_score"] if row["physiological_score"] is not None else "",
                    row["recommendation_method"] or "",
                    row["state_label"] or "",
                    row["state_confidence"] if row["state_confidence"] is not None else "",
                ]
            )
        return output.getvalue()

    def reset_student_history(self, student_id: str, *, raw_root: Optional[str] = None) -> None:
        """Delete this student's data, including the student row and raw files."""
        self._forget_student(student_id, raw_root=raw_root, keep_student=False)

    def _forget_student(
        self,
        student_id: str,
        *,
        raw_root: Optional[str],
        keep_student: bool,
    ) -> None:
        from app.config import RAW_DATA_DIR

        session_ids = [
            row["session_id"]
            for row in self.conn.execute(
                "SELECT session_id FROM sessions WHERE student_id = ?",
                (student_id,),
            ).fetchall()
        ]
        stored_paths = [
            row["path"]
            for row in self.conn.execute(
                """
                SELECT path FROM sensor_recordings
                WHERE session_id IN (
                    SELECT session_id FROM sessions WHERE student_id = ?
                )
                """,
                (student_id,),
            ).fetchall()
        ]
        root = Path(RAW_DATA_DIR if raw_root is None else raw_root)
        unlink_pilot_files(session_ids, stored_paths, raw_root=root)
        with self.conn:
            self.conn.execute(
                "DELETE FROM personalization_updates WHERE student_id = ?",
                (student_id,),
            )
            self.conn.execute(
                "DELETE FROM activity_responses WHERE student_id = ?",
                (student_id,),
            )
            self.conn.execute(
                "DELETE FROM recommendations WHERE student_id = ?",
                (student_id,),
            )
            self.conn.execute(
                """
                DELETE FROM feature_windows
                WHERE session_id IN (
                    SELECT session_id FROM sessions WHERE student_id = ?
                )
                """,
                (student_id,),
            )
            self.conn.execute(
                """
                DELETE FROM sensor_recordings
                WHERE session_id IN (
                    SELECT session_id FROM sessions WHERE student_id = ?
                )
                """,
                (student_id,),
            )
            self.conn.execute(
                "DELETE FROM sessions WHERE student_id = ?",
                (student_id,),
            )
            if not keep_student:
                self.conn.execute(
                    "DELETE FROM students WHERE student_id = ?",
                    (student_id,),
                )

    # ── sessions ─────────────────────────────────────────────────────

    def create_session(
        self,
        session_id: str,
        *,
        student_id: Optional[str] = None,
        need: Optional[str] = None,
        available_time_seconds: Optional[int] = None,
        context: Optional[Mapping[str, Any]] = None,
        quality_status: Optional[str] = None,
        recommendation_method: Optional[str] = None,
        device: Optional[str] = None,
        firmware_version: Optional[str] = None,
        contract_version: Optional[str] = None,
        started_at: Optional[str] = None,
        state_label: Optional[str] = None,
        state_confidence: Optional[float] = None,
    ) -> str:
        """Create a session; ``state_label`` is the Model 1
        sensor-pattern category observed at session start (context
        only, NULL when no state was estimated)."""
        if student_id is not None:
            self.upsert_student(student_id)
        self.conn.execute(
            """
            INSERT INTO sessions (
                session_id, student_id, started_at, need,
                available_time_seconds, context_json, quality_status,
                recommendation_method, device, firmware_version,
                contract_version, state_label, state_confidence
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session_id,
                student_id,
                started_at or _utc_now(),
                need,
                available_time_seconds,
                json.dumps(dict(context)) if context else None,
                quality_status,
                recommendation_method,
                device,
                firmware_version,
                contract_version,
                state_label,
                state_confidence,
            ),
        )
        self.conn.commit()
        return session_id

    def end_session(self, session_id: str, *, ended_at: Optional[str] = None) -> None:
        self.conn.execute(
            "UPDATE sessions SET ended_at = ? WHERE session_id = ?",
            (ended_at or _utc_now(), session_id),
        )
        self.conn.commit()

    def discard_session(self, session_id: str) -> None:
        """Delete everything written for one session.

        What a student cancels never happened: the pre window existed only
        to make the recommendation, so no response, no feature window, no
        recommendation and no session row are left behind.
        """
        with self.conn:
            self.conn.execute(
                """
                DELETE FROM personalization_updates
                WHERE response_id IN (
                    SELECT response_id FROM activity_responses
                    WHERE session_id = ?
                )
                """,
                (session_id,),
            )
            self.conn.execute(
                "DELETE FROM activity_responses WHERE session_id = ?",
                (session_id,),
            )
            self.conn.execute(
                "DELETE FROM recommendations WHERE session_id = ?", (session_id,)
            )
            self.conn.execute(
                "DELETE FROM feature_windows WHERE session_id = ?", (session_id,)
            )
            self.conn.execute(
                "DELETE FROM sensor_recordings WHERE session_id = ?", (session_id,)
            )
            self.conn.execute(
                "DELETE FROM sessions WHERE session_id = ?", (session_id,)
            )

    # ── recordings / activities / recommendations ────────────────────

    def log_recording(
        self,
        session_id: str,
        *,
        path: str,
        contract_version: Optional[str] = None,
        sampling_rate_hz: Optional[float] = None,
        device: Optional[str] = None,
        firmware_version: Optional[str] = None,
        received_at: Optional[str] = None,
    ) -> int:
        cur = self.conn.execute(
            """
            INSERT INTO sensor_recordings (
                session_id, path, contract_version, sampling_rate_hz,
                device, firmware_version, received_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session_id,
                path,
                contract_version,
                sampling_rate_hz,
                device,
                firmware_version,
                received_at or _utc_now(),
            ),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def seed_activities(self, catalog) -> int:
        """Insert/refresh the activity catalogue (idempotent)."""
        rows = [
            (
                a.activity_id,
                a.name,
                a.category,
                a.default_duration_seconds,
                _bool_to_int(a.active),
            )
            for a in catalog.list(active_only=False)
        ]
        self.conn.executemany(
            """
            INSERT INTO activities (
                activity_id, name, category, default_duration_seconds, active
            ) VALUES (?, ?, ?, ?, ?)
            ON CONFLICT (activity_id) DO UPDATE SET
                name = excluded.name,
                category = excluded.category,
                default_duration_seconds = excluded.default_duration_seconds,
                active = excluded.active
            """,
            rows,
        )
        self.conn.commit()
        return len(rows)

    def log_recommendation(
        self,
        *,
        session_id: Optional[str],
        student_id: Optional[str],
        need: Optional[str],
        available_time_seconds: Optional[int],
        activity_id: Optional[str],
        score: Optional[float],
        rank: int = 1,
        reason: Optional[str] = None,
        method: Optional[str] = None,
        quality_status: Optional[str] = None,
        accepted: Optional[bool] = None,
        created_at: Optional[str] = None,
        state_label: Optional[str] = None,
    ) -> int:
        """Log one recommendation; ``state_label`` records the Model 1
        state context it was made under (NULL when none was used)."""
        cur = self.conn.execute(
            """
            INSERT INTO recommendations (
                session_id, student_id, created_at, need,
                available_time_seconds, activity_id, score, rank, reason,
                method, quality_status, accepted, accepted_at, state_label
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session_id,
                student_id,
                created_at or _utc_now(),
                need,
                available_time_seconds,
                activity_id,
                score,
                rank,
                reason,
                method,
                quality_status,
                _bool_to_int(accepted),
                _utc_now() if accepted else None,
                state_label,
            ),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def log_feature_window(
        self,
        *,
        session_id: Optional[str],
        phase: str,
        window_features,
    ) -> int:
        if phase not in ("pre", "post"):
            raise ValueError("phase must be 'pre' or 'post'")
        meta = window_features.meta
        cur = self.conn.execute(
            """
            INSERT INTO feature_windows (
                session_id, phase, window_index, start_time_ms, end_time_ms,
                feature_version, features_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session_id,
                phase,
                meta.window_index,
                meta.start_time_ms,
                meta.end_time_ms,
                window_features.version,
                json.dumps(window_features.to_dict(), default=str),
            ),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def log_response(
        self,
        analysis: ResponseAnalysis,
        *,
        session_id: Optional[str] = None,
        recommendation_id: Optional[int] = None,
        student_id: Optional[str] = None,
        started_at: Optional[str] = None,
        ended_at: Optional[str] = None,
    ) -> int:
        """Persist a response and record the personalization update."""
        subjective = analysis.subjective
        physiological = analysis.physiological
        cur = self.conn.execute(
            """
            INSERT INTO activity_responses (
                session_id, recommendation_id, student_id, activity_id, need,
                started_at, ended_at, duration_seconds, completed,
                subjective_helped, subjective_rating, subjective_notes,
                subjective_score, physiological_score,
                physiological_reliable, physiological_features_json,
                response_method, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session_id,
                recommendation_id,
                student_id,
                analysis.activity_id,
                analysis.need,
                started_at,
                ended_at,
                analysis.duration_seconds,
                _bool_to_int(analysis.completed),
                _bool_to_int(subjective.helped),
                subjective.rating,
                subjective.notes,
                analysis.subjective_score,
                analysis.physiological_score,
                _bool_to_int(physiological.reliable),
                json.dumps(physiological.to_dict(), default=str),
                analysis.method,
                _utc_now(),
            ),
        )
        response_id = int(cur.lastrowid)
        self.conn.execute(
            """
            INSERT INTO personalization_updates (
                student_id, activity_id, need, response_id,
                observed_subjective, observed_physiological, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                student_id,
                analysis.activity_id,
                analysis.need,
                response_id,
                _bool_to_int(analysis.subjective_score is not None),
                _bool_to_int(
                    analysis.physiological_score is not None
                    and physiological.reliable
                ),
                _utc_now(),
            ),
        )
        self.conn.commit()
        return response_id

    # ── read-back / personalization ──────────────────────────────────

    def load_outcomes(self, student_id: str) -> List[ActivityOutcome]:
        """Load a student's recorded outcomes for personalization."""
        rows = self.conn.execute(
            """
            SELECT activity_id, need, session_id, duration_seconds, completed,
                   subjective_score, physiological_score,
                   physiological_reliable
            FROM activity_responses
            WHERE student_id = ?
            ORDER BY response_id
            """,
            (student_id,),
        ).fetchall()
        return [
            ActivityOutcome(
                activity_id=row["activity_id"],
                need=row["need"],
                completed=bool(row["completed"]),
                duration_seconds=row["duration_seconds"],
                subjective_score=row["subjective_score"],
                physiological_score=row["physiological_score"],
                physiological_reliable=bool(row["physiological_reliable"]),
                session_id=row["session_id"] or "",
            )
            for row in rows
        ]

    def load_profile(self, student_id: str) -> PersonalizationProfile:
        """Build a :class:`PersonalizationProfile` from stored outcomes."""
        return PersonalizationProfile(student_id, outcomes=self.load_outcomes(student_id))

    def load_state_outcomes(self, student_id: str) -> List[StateOutcome]:
        """Load past outcomes joined with each session's Model 1 state.

        Feeds :class:`app.advisor.OutcomeHistory` — the "what helped
        this student in moments like this" lookup.  Sessions recorded
        without a state yield ``state=None`` (counted under need only).
        """
        rows = self.conn.execute(
            """
            SELECT r.activity_id, r.need, s.state_label AS state,
                   r.subjective_score, r.completed
            FROM activity_responses AS r
            LEFT JOIN sessions AS s ON s.session_id = r.session_id
            WHERE r.student_id = ?
            ORDER BY r.response_id
            """,
            (student_id,),
        ).fetchall()
        return [
            StateOutcome(
                activity_id=row["activity_id"],
                need=row["need"] or "",
                state=row["state"],
                subjective_score=row["subjective_score"],
                completed=bool(row["completed"]),
            )
            for row in rows
        ]

    def student_session_history(self, student_id: str) -> List[dict]:
        """Past sessions for one student, newest first.

        Each row carries the feeling the student picked when it was
        saved, the need, whether they said the activity helped, and the
        heart-rate and GSR levels from the pre and post windows.
        """
        rows = self.conn.execute(
            """
            SELECT r.activity_id, r.need, r.subjective_helped, r.created_at,
                   s.started_at, s.context_json,
                   pre.features_json AS pre_json,
                   post.features_json AS post_json
            FROM activity_responses AS r
            LEFT JOIN sessions AS s ON s.session_id = r.session_id
            LEFT JOIN feature_windows AS pre
                ON pre.feature_window_id = (
                    SELECT feature_window_id FROM feature_windows
                    WHERE session_id = r.session_id AND phase = 'pre'
                    ORDER BY feature_window_id DESC LIMIT 1
                )
            LEFT JOIN feature_windows AS post
                ON post.feature_window_id = (
                    SELECT feature_window_id FROM feature_windows
                    WHERE session_id = r.session_id AND phase = 'post'
                    ORDER BY feature_window_id DESC LIMIT 1
                )
            WHERE r.student_id = ?
            ORDER BY r.response_id DESC
            """,
            (student_id,),
        ).fetchall()
        history = []
        for row in rows:
            pre = _json_object(row["pre_json"])
            post = _json_object(row["post_json"])
            context = _json_object(row["context_json"])
            history.append(
                {
                    "activity_id": row["activity_id"],
                    "need": row["need"],
                    "feeling": context.get("feeling"),
                    "subjective_helped": row["subjective_helped"],
                    "started_at": row["started_at"],
                    "created_at": row["created_at"],
                    "heart_before": pre.get("hr_median_bpm"),
                    "heart_after": post.get("hr_median_bpm"),
                    "gsr_before": pre.get("gsr_median_adc"),
                    "gsr_after": post.get("gsr_median_adc"),
                }
            )
        return history

    def recent_responses(self, student_id: str, *, limit: int = 20) -> List[sqlite3.Row]:
        return self.conn.execute(
            """
            SELECT response_id, activity_id, need, completed, duration_seconds,
                   subjective_helped, subjective_rating, subjective_score,
                   physiological_score, physiological_reliable, created_at
            FROM activity_responses
            WHERE student_id = ?
            ORDER BY response_id DESC
            LIMIT ?
            """,
            (student_id, limit),
        ).fetchall()

    def activity_use_counts(self, student_id: str) -> Dict[str, int]:
        """How often each activity has been recorded for one student.

        Feeds the dashboard's "try every activity once" rotation: the
        least-used activity for a reading's need becomes the suggestion.
        """
        rows = self.conn.execute(
            """
            SELECT activity_id, COUNT(*) AS times
            FROM activity_responses
            WHERE student_id = ?
            GROUP BY activity_id
            """,
            (student_id,),
        ).fetchall()
        return {
            row["activity_id"]: int(row["times"])
            for row in rows
            if row["activity_id"]
        }

    def get_session(self, session_id: str) -> Optional[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM sessions WHERE session_id = ?", (session_id,)
        ).fetchone()

    def session_count(self) -> int:
        return int(self.conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0])
