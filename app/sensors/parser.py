"""
MindMitra - ESP32 CSV Parser
=============================
Parses a single line from the ESP32 serial stream into a normalized
RawReading, or reports why the line could not be used.

Design rules (docs/DATA_CONTRACT.md):
    - Only rows with exactly 11 fields are data rows.
    - Startup/debug text and headers are skipped, not treated as data.
      Header detection ignores spaces around the commas, so an older
      firmware that printed ``time_ms, ir, bpm, ...`` is still recognised
      as a header rather than counted as a malformed row.  Whitespace
      around data fields is likewise tolerated.
    - Non-numeric numeric fields make a row malformed (rejected).
    - Integer fields accept integral decimals (older firmware printed
      ``40.0``), but reject non-integral/non-finite values, so old
      captures remain replayable without loosening the contract.
    - Non-finite values (nan/inf) and empty float fields are stored as
      null with a quality flag; a missing value is never turned into zero.
    - The host adds session id, firmware version, device, and a UTC
      receive timestamp.  The firmware's ``time_ms`` is preserved as-is.

This module performs no physiological interpretation and no unit
conversion; it only validates structure and records what arrived.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Optional, Tuple

from app.sensors.contract import (
    CONTRACT_VERSION,
    FIELDS,
    FLOAT_FIELDS,
    HEADER_ROW,
    INTEGER_FIELDS,
)


class ParseStatus(str, Enum):
    """Outcome of parsing a single serial line."""

    OK = "ok"
    HEADER = "header"
    SKIPPED = "skipped"
    WRONG_FIELD_COUNT = "wrong_field_count"
    MALFORMED = "malformed"


def _is_header_row(text: str) -> bool:
    """True when a line is the CSV header, ignoring spaces around fields.

    Older firmware sometimes printed the header as
    ``time_ms, ir, bpm, ...`` (spaces after the commas).  Those lines have
    commas, so without this check they would be parsed as data and
    rejected as malformed; recognising them as a header keeps the counts
    honest.  Comparing against ``FIELDS`` is unambiguous because data rows
    carry numbers, not field names.
    """
    return tuple(part.strip() for part in text.split(",")) == FIELDS


@dataclass
class RawReading:
    """
    One accepted ESP32 data row plus host-side metadata.

    Raw sensor values are stored unmodified.  ``None`` means the field
    arrived as a non-finite value (see ``quality_flags``); it never means
    "zero" and must not be silently substituted downstream.
    """

    time_ms: int
    ir: int
    bpm: Optional[float]
    gsr_adc: int
    ax: Optional[float]
    ay: Optional[float]
    az: Optional[float]
    gx: Optional[float]
    gy: Optional[float]
    gz: Optional[float]
    accel_magnitude: Optional[float]
    received_at_utc: datetime
    session_id: str = ""
    firmware_version: Optional[str] = None
    device: Optional[str] = None
    contract_version: str = CONTRACT_VERSION
    quality_flags: Tuple[str, ...] = ()
    raw_line: str = ""

    def to_dict(self) -> dict:
        """Flatten the reading into a JSON/CSV-friendly dictionary."""
        return {
            "session_id": self.session_id,
            "received_at_utc": self.received_at_utc.isoformat(),
            "time_ms": self.time_ms,
            "ir": self.ir,
            "bpm": self.bpm,
            "gsr_adc": self.gsr_adc,
            "ax": self.ax,
            "ay": self.ay,
            "az": self.az,
            "gx": self.gx,
            "gy": self.gy,
            "gz": self.gz,
            "accel_magnitude": self.accel_magnitude,
            "firmware_version": self.firmware_version,
            "device": self.device,
            "contract_version": self.contract_version,
            "quality_flags": "|".join(self.quality_flags),
        }


@dataclass
class ParseOutcome:
    """Result of parsing one line: either a reading or a diagnostic."""

    status: ParseStatus
    raw_line: str
    reading: Optional[RawReading] = None
    error: Optional[str] = None


def parse_line(
    line: str,
    *,
    received_at_utc: Optional[datetime] = None,
    session_id: str = "",
    firmware_version: Optional[str] = None,
    device: Optional[str] = None,
) -> ParseOutcome:
    """
    Parse one ESP32 serial line.

    Args:
        line: The raw line (with or without trailing newline).
        received_at_utc: Host receive time.  Must be timezone-aware.
            Defaults to ``datetime.now(timezone.utc)``.
        session_id: Collection session identifier.
        firmware_version: Firmware version string, if known.
        device: Device identifier, if known.

    Returns:
        A ParseOutcome whose ``status`` is one of ParseStatus.
    """
    if received_at_utc is None:
        received_at_utc = datetime.now(timezone.utc)
    elif received_at_utc.tzinfo is None or received_at_utc.utcoffset() is None:
        raise ValueError("received_at_utc must be timezone-aware")

    raw_line = line.rstrip("\r\n")
    stripped = raw_line.strip()

    if not stripped:
        return ParseOutcome(status=ParseStatus.SKIPPED, raw_line=raw_line)

    if stripped == HEADER_ROW or _is_header_row(stripped):
        return ParseOutcome(status=ParseStatus.HEADER, raw_line=raw_line)

    if stripped.startswith("#"):
        return ParseOutcome(status=ParseStatus.SKIPPED, raw_line=raw_line)

    # A line without commas cannot be an 11-field data row; treat it as
    # startup/debug text rather than a malformed record.
    if "," not in stripped:
        return ParseOutcome(status=ParseStatus.SKIPPED, raw_line=raw_line)

    parts = [p.strip() for p in stripped.split(",")]

    if len(parts) != len(FIELDS):
        return ParseOutcome(
            status=ParseStatus.WRONG_FIELD_COUNT,
            raw_line=raw_line,
            error=f"expected {len(FIELDS)} fields, got {len(parts)}",
        )

    values: dict = {}
    quality_flags = []

    for name, text in zip(FIELDS, parts):
        if name in INTEGER_FIELDS:
            try:
                values[name] = int(text)
            except (TypeError, ValueError):
                # Older firmware/collectors printed integer fields as
                # decimal floats (e.g. "40.0").  Accept them when the
                # value is integral so old captures stay replayable; a
                # genuinely non-integer or non-finite value is malformed.
                try:
                    number = float(text)
                except (TypeError, ValueError):
                    return ParseOutcome(
                        status=ParseStatus.MALFORMED,
                        raw_line=raw_line,
                        error=f"field '{name}' is not an integer: {text!r}",
                    )
                if not (math.isfinite(number) and number.is_integer()):
                    return ParseOutcome(
                        status=ParseStatus.MALFORMED,
                        raw_line=raw_line,
                        error=f"field '{name}' is not an integer: {text!r}",
                    )
                values[name] = int(number)
        else:
            if text == "":
                # Missing (empty) float field: store null, never zero.
                values[name] = None
                quality_flags.append(f"missing:{name}")
                continue
            try:
                number = float(text)
            except (TypeError, ValueError):
                return ParseOutcome(
                    status=ParseStatus.MALFORMED,
                    raw_line=raw_line,
                    error=f"field '{name}' is not a number: {text!r}",
                )
            if not math.isfinite(number):
                values[name] = None
                quality_flags.append(f"non_finite:{name}")
            else:
                values[name] = number

    reading = RawReading(
        time_ms=values["time_ms"],
        ir=values["ir"],
        bpm=values["bpm"],
        gsr_adc=values["gsr_adc"],
        ax=values["ax"],
        ay=values["ay"],
        az=values["az"],
        gx=values["gx"],
        gy=values["gy"],
        gz=values["gz"],
        accel_magnitude=values["accel_magnitude"],
        received_at_utc=received_at_utc,
        session_id=session_id,
        firmware_version=firmware_version,
        device=device,
        contract_version=CONTRACT_VERSION,
        quality_flags=tuple(quality_flags),
        raw_line=raw_line,
    )
    return ParseOutcome(status=ParseStatus.OK, raw_line=raw_line, reading=reading)


def describe_line(line: str) -> str:
    """Describe a raw serial line and how :func:`parse_line` classified it.

    Temporary diagnostic aid for the live dashboard.  It reports the parser's
    verdict together with the number of comma-separated fields actually
    detected and the raw line itself, so a stream that is being rejected in
    bulk (e.g. every line counted as ``WRONG_FIELD_COUNT``) can be inspected
    without weakening validation or changing the firmware contract::

        ok (detected 11 fields): '40,118213,69.4,501,...'
        wrong_field_count (detected 12 fields): '...'

    This exists purely to make the *raw* input visible while diagnosing the
    serial link; it never alters parsing.
    """
    outcome = parse_line(line)
    body = line.rstrip("\r\n")
    stripped = body.strip()
    detected = 0 if stripped == "" else len(stripped.split(","))
    detail = f"{outcome.status.value} (detected {detected} fields)"
    if outcome.error:
        detail += f": {outcome.error}"
    return f"{detail}: {body!r}"
