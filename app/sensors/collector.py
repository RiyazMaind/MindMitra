"""
MindMitra - Ingestion Collector
================================
Reads lines from a ReadingSource, parses them against the ESP32 contract,
stamps each accepted reading with host-side metadata, and persists raw
readings plus rejected-line diagnostics through a store.

This is the software boundary described in docs/ARCHITECTURE.md: raw
values are stored before any processing or interpretation.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from app.sensors.parser import ParseStatus, parse_line
from app.sensors.sources import ReadingSource


def new_session_id(prefix: str = "session") -> str:
    """Create a unique, sortable session id (UTC timestamp + random suffix)."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    return f"{prefix}-{stamp}-{uuid.uuid4().hex[:8]}"


@dataclass
class SessionSummary:
    """Counters and output paths for one ingestion run."""

    session_id: str
    started_at_utc: datetime
    ended_at_utc: datetime
    total_lines: int
    valid_rows: int
    header_lines: int
    skipped_lines: int
    wrong_field_count: int
    malformed_rows: int
    readings_path: str
    errors_path: str

    @property
    def rejected_rows(self) -> int:
        return self.wrong_field_count + self.malformed_rows


class IngestionCollector:
    """
    Drives a source -> parser -> store pipeline.

    Args:
        source: A ReadingSource.
        store: A store exposing ``open``, ``write_reading``,
            ``write_rejected``, ``close``, ``readings_path`` and
            ``errors_path`` (see RawCsvStore).
        session_id: Identifier stamped onto every record.
        firmware_version: Optional firmware version string.
        device: Optional device identifier.
        max_valid: Stop after this many accepted rows (useful for tests
            and bounded captures).
        duration_seconds: Stop after this much wall-clock time.
    """

    def __init__(
        self,
        source: ReadingSource,
        store,
        *,
        session_id: Optional[str] = None,
        firmware_version: Optional[str] = None,
        device: Optional[str] = None,
        max_valid: Optional[int] = None,
        duration_seconds: Optional[float] = None,
        clock=time.monotonic,
    ) -> None:
        self.source = source
        self.store = store
        self.session_id = session_id or new_session_id()
        self.firmware_version = firmware_version
        self.device = device
        self.max_valid = max_valid
        self.duration_seconds = duration_seconds
        self._clock = clock

    def run(self) -> SessionSummary:
        started = datetime.now(timezone.utc)
        start_clock = self._clock()

        total_lines = 0
        valid_rows = 0
        header_lines = 0
        skipped_lines = 0
        wrong_field_count = 0
        malformed_rows = 0

        self.store.open()
        try:
            while True:
                if self.max_valid is not None and valid_rows >= self.max_valid:
                    break
                if (
                    self.duration_seconds is not None
                    and (self._clock() - start_clock) >= self.duration_seconds
                ):
                    break

                line = self.source.readline()
                if line is None:
                    break
                if line == "":
                    # Read timeout (live serial); keep waiting.
                    continue

                total_lines += 1
                received_at_utc = datetime.now(timezone.utc)
                outcome = parse_line(
                    line,
                    received_at_utc=received_at_utc,
                    session_id=self.session_id,
                    firmware_version=self.firmware_version,
                    device=self.device,
                )

                if outcome.status == ParseStatus.OK:
                    self.store.write_reading(outcome.reading)
                    valid_rows += 1
                elif outcome.status == ParseStatus.HEADER:
                    header_lines += 1
                elif outcome.status == ParseStatus.SKIPPED:
                    skipped_lines += 1
                else:
                    if outcome.status == ParseStatus.WRONG_FIELD_COUNT:
                        wrong_field_count += 1
                    else:
                        malformed_rows += 1
                    self.store.write_rejected(
                        received_at_utc=received_at_utc,
                        status=outcome.status,
                        error=outcome.error,
                        raw_line=outcome.raw_line,
                    )
        finally:
            self.store.close()
            self.source.close()

        ended = datetime.now(timezone.utc)
        return SessionSummary(
            session_id=self.session_id,
            started_at_utc=started,
            ended_at_utc=ended,
            total_lines=total_lines,
            valid_rows=valid_rows,
            header_lines=header_lines,
            skipped_lines=skipped_lines,
            wrong_field_count=wrong_field_count,
            malformed_rows=malformed_rows,
            readings_path=self.store.readings_path,
            errors_path=self.store.errors_path,
        )
