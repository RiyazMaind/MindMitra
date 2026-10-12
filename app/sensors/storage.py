"""
MindMitra - Raw CSV Storage
============================
Writes accepted readings and rejected-line diagnostics to local CSV files.

Raw sensor values are stored unmodified, with host-side metadata, before
any processing.  Malformed/rejected lines are preserved separately so a
session can be audited and re-parsed.  See docs/DATA_CONTRACT.md.
"""

from __future__ import annotations

import csv
import os
from datetime import datetime
from typing import Optional

from app.sensors.contract import CONTRACT_VERSION
from app.sensors.parser import RawReading


# Accepted reading records, in output order.  metadata first, then raw
# sensor fields, then quality + the original line for troubleshooting.
READING_COLUMNS = [
    "session_id",
    "received_at_utc",
    "contract_version",
    "firmware_version",
    "device",
    "time_ms",
    "ir",
    "bpm",
    "gsr_adc",
    "ax",
    "ay",
    "az",
    "gx",
    "gy",
    "gz",
    "accel_magnitude",
    "quality_flags",
    "raw_line",
]

# Rejected/skipped line diagnostics.
ERROR_COLUMNS = [
    "session_id",
    "received_at_utc",
    "status",
    "error",
    "raw_line",
]


def _fmt(value) -> str:
    """Format a value for CSV: None -> blank, datetime -> ISO string."""
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def _status_value(status) -> str:
    return status.value if hasattr(status, "value") else str(status)


class RawCsvStore:
    """
    CSV-backed store for one ingestion session.

    Usage::

        with RawCsvStore("data/raw", session_id="sess-1") as store:
            store.write_reading(reading)
            store.write_rejected(received_at_utc=ts, status="malformed",
                                 error="...", raw_line="...")
    """

    def __init__(
        self,
        output_dir: str,
        session_id: str,
        contract_version: str = CONTRACT_VERSION,
    ) -> None:
        self.output_dir = output_dir
        self.session_id = session_id
        self.contract_version = contract_version
        self.readings_path = os.path.join(output_dir, f"{session_id}.csv")
        self.errors_path = os.path.join(output_dir, f"{session_id}.errors.csv")
        self._readings_file = None
        self._errors_file = None
        self._readings_writer = None
        self._errors_writer = None

    # ── lifecycle ────────────────────────────────────────────────────

    def open(self) -> None:
        if self._readings_file is not None:
            return
        os.makedirs(self.output_dir, exist_ok=True)
        self._readings_file = open(
            self.readings_path, "w", newline="", encoding="utf-8"
        )
        self._errors_file = open(self.errors_path, "w", newline="", encoding="utf-8")
        self._readings_writer = csv.writer(self._readings_file)
        self._errors_writer = csv.writer(self._errors_file)
        self._readings_writer.writerow(READING_COLUMNS)
        self._errors_writer.writerow(ERROR_COLUMNS)

    def close(self) -> None:
        if self._readings_file is not None:
            self._readings_file.close()
            self._readings_file = None
        if self._errors_file is not None:
            self._errors_file.close()
            self._errors_file = None

    def __enter__(self) -> "RawCsvStore":
        self.open()
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    # ── writers ──────────────────────────────────────────────────────

    def _require_open(self) -> None:
        if self._readings_writer is None:
            raise RuntimeError("RawCsvStore.open() must be called before writing")

    def write_reading(self, reading: RawReading) -> None:
        """Append one accepted reading to the raw CSV."""
        self._require_open()
        row = [
            reading.session_id,
            _fmt(reading.received_at_utc),
            reading.contract_version,
            _fmt(reading.firmware_version),
            _fmt(reading.device),
            reading.time_ms,
            reading.ir,
            _fmt(reading.bpm),
            reading.gsr_adc,
            _fmt(reading.ax),
            _fmt(reading.ay),
            _fmt(reading.az),
            _fmt(reading.gx),
            _fmt(reading.gy),
            _fmt(reading.gz),
            _fmt(reading.accel_magnitude),
            "|".join(reading.quality_flags),
            reading.raw_line,
        ]
        self._readings_writer.writerow(row)

    def write_rejected(
        self,
        *,
        received_at_utc: datetime,
        status,
        error: Optional[str],
        raw_line: str,
    ) -> None:
        """Append one rejected/skipped line diagnostic to the errors CSV."""
        self._require_open()
        self._errors_writer.writerow(
            [
                self.session_id,
                _fmt(received_at_utc),
                _status_value(status),
                _fmt(error),
                raw_line,
            ]
        )
