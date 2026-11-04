"""Consented-pilot rules: consent status, withdrawal, and coverage.

See docs/PILOT_PROTOCOL.md.
"""

from app.pilot.consent import (
    CONSENT_GRANTED,
    CONSENT_WITHDRAWN,
    ConsentRequired,
    PilotSourceError,
)

__all__ = [
    "CONSENT_GRANTED",
    "CONSENT_WITHDRAWN",
    "ConsentRequired",
    "PilotSourceError",
]
