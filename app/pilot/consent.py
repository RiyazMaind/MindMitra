"""Consent statuses used by the pilot (docs/PILOT_PROTOCOL.md)."""

from __future__ import annotations

from typing import Optional

CONSENT_GRANTED = "granted"
CONSENT_WITHDRAWN = "withdrawn"
CONSENT_STATUSES = frozenset({CONSENT_GRANTED, CONSENT_WITHDRAWN})

# The guided UI's placeholder. A shared id would mix several people into
# one history, so it cannot carry pilot consent.
SHARED_STUDENT_ID = "student"


class ConsentRequired(Exception):
    """A pilot session was requested without granted consent."""

    def __init__(self, student_id: str) -> None:
        self.student_id = student_id
        super().__init__(
            "A pilot session needs consent status 'granted' on a "
            f"pseudonymous id (id {student_id!r})."
        )


class PilotSourceError(Exception):
    """A pilot session was pointed at the simulator."""

    def __init__(self, student_id: str) -> None:
        self.student_id = student_id
        super().__init__(
            "A consented pilot session reads the wrist device. "
            f"Refused a simulator window for {student_id!r}."
        )


def pilot_consent_ok(student_id: str, status: Optional[str]) -> bool:
    """True when this id may start a consented pilot session."""
    return (
        bool(student_id)
        and student_id != SHARED_STUDENT_ID
        and status == CONSENT_GRANTED
    )
