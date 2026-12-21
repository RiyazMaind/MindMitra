"""
Tests for MindMitra sensor ingestion
=====================================
Covers the transport sources, raw CSV storage, and the ingestion
collector that ties them together.

No hardware is required: a file fixture and an injected fake serial
object stand in for the ESP32.
"""

import csv
import os
from datetime import datetime, timezone

import pytest

from app.sensors.collector import IngestionCollector, new_session_id
from app.sensors.contract import CONTRACT_VERSION
from app.sensors.parser import parse_line
from app.sensors.sources import (
    FileSource,
    IterableSource,
    SerialSource,
    open_source,
)
from app.sensors.storage import ERROR_COLUMNS, READING_COLUMNS, RawCsvStore

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "esp32_sample.csv")


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


# ── Sources ──────────────────────────────────────────────────────────


class TestIterableSource:
    def test_yields_lines_then_none(self):
        src = IterableSource(["a\n", "b\n"])
        assert src.readline() == "a\n"
        assert src.readline() == "b\n"
        assert src.readline() is None

    def test_iterable_protocol(self):
        with IterableSource(["x\n", "y\n"]) as src:
            assert list(src) == ["x\n", "y\n"]

    def test_close(self):
        src = IterableSource(["a\n"])
        src.close()
        assert src.readline() is None


class TestFileSource:
    def test_reads_fixture(self):
        with FileSource(FIXTURE) as src:
            lines = [ln for ln in src if ln.strip()]
        assert any(ln.startswith("32640,") for ln in lines)

    def test_missing_file_raises(self):
        with pytest.raises(FileNotFoundError):
            FileSource("does/not/exist.csv").readline()


class FakeSerial:
    """Minimal stand-in for pyserial's Serial used in tests."""

    def __init__(self, lines):
        self._lines = list(lines)
        self.closed = False

    def readline(self):
        if self._lines:
            return self._lines.pop(0)
        return b""

    def close(self):
        self.closed = True

    def write(self, data):
        self.written = getattr(self, "written", b"") + data
        return len(data)


class TestSerialSource:
    def test_reads_and_decodes_lines(self):
        fake = FakeSerial([b"1,2\n", b"3,4\n"])
        src = SerialSource("COM_TEST", serial_factory=lambda **kw: fake)
        assert src.readline() == "1,2\n"
        assert src.readline() == "3,4\n"
        assert src.readline() == ""  # timeout returns empty string
        src.close()
        assert fake.closed
        assert src.readline() is None

    def test_passes_connection_settings(self):
        captured = {}

        def factory(**kwargs):
            captured.update(kwargs)
            return FakeSerial([])

        src = SerialSource(
            "COM7", baud_rate=9600, timeout=2.5, serial_factory=factory
        )
        src.readline()
        assert captured["port"] == "COM7"
        assert captured["baudrate"] == 9600
        assert captured["timeout"] == 2.5

    def test_writes_a_vibrate_command_to_the_wearable(self):
        fake = FakeSerial([])
        src = SerialSource("COM_TEST", serial_factory=lambda **kw: fake)
        src.write_line("VIBRATE")
        assert fake.written == b"VIBRATE\n"
        src.close()


class TestOpenSource:
    def test_open_file_source(self):
        src = open_source("file", path=FIXTURE)
        assert isinstance(src, FileSource)

    def test_open_iterable_source(self):
        src = open_source("iterable", lines=["a\n"])
        assert isinstance(src, IterableSource)

    def test_open_serial_source(self):
        src = open_source("serial", port="COM1", serial_factory=lambda **kw: FakeSerial([]))
        assert isinstance(src, SerialSource)

    def test_unknown_kind_raises(self):
        with pytest.raises(ValueError):
            open_source("nonsense")


# ── Storage ──────────────────────────────────────────────────────────


class TestRawCsvStore:
    def test_writes_readings_and_errors(self, tmp_path):
        store = RawCsvStore(str(tmp_path), "sess-1")
        with store:
            reading = parse_line(
                "32640,118213,69.4,501,-0.40,-4.11,9.24,0.071,0.143,-0.044,10.13",
                received_at_utc=datetime.now(timezone.utc),
                session_id="sess-1",
            ).reading
            store.write_reading(reading)
            store.write_rejected(
                received_at_utc=datetime.now(timezone.utc),
                status="wrong_field_count",
                error="expected 11 fields, got 2",
                raw_line="1,2",
            )

        rows = read_csv(store.readings_path)
        assert len(rows) == 1
        assert set(rows[0].keys()) == set(READING_COLUMNS)
        assert rows[0]["session_id"] == "sess-1"
        assert rows[0]["time_ms"] == "32640"
        assert rows[0]["contract_version"] == CONTRACT_VERSION

        errors = read_csv(store.errors_path)
        assert len(errors) == 1
        assert set(errors[0].keys()) == set(ERROR_COLUMNS)
        assert errors[0]["raw_line"] == "1,2"

    def test_none_values_are_written_blank(self, tmp_path):
        store = RawCsvStore(str(tmp_path), "sess-2")
        with store:
            reading = parse_line(
                "1,2,nan,4,5,6,7,8,9,10,11",
                session_id="sess-2",
            ).reading
            store.write_reading(reading)
        rows = read_csv(store.readings_path)
        assert rows[0]["bpm"] == ""
        assert rows[0]["quality_flags"] == "non_finite:bpm"


# ── Collector (integration) ──────────────────────────────────────────


class TestIngestionCollector:
    def test_end_to_end_from_file(self, tmp_path):
        source = FileSource(FIXTURE)
        store = RawCsvStore(str(tmp_path), "sess-e2e")
        collector = IngestionCollector(
            source,
            store,
            session_id="sess-e2e",
            firmware_version="mindmitra-esp32-v0.1",
            device="ESP32-S3",
        )
        summary = collector.run()

        # Fixture: 2 comments/header skipped(3) + 1 debug skip,
        # 4 valid rows (one with nan flag), 1 wrong-field row.
        assert summary.total_lines == 9
        assert summary.valid_rows == 4
        assert summary.wrong_field_count == 1
        assert summary.malformed_rows == 0
        assert summary.skipped_lines == 3  # 2 comments + 1 debug line
        assert summary.header_lines == 1

        rows = read_csv(store.readings_path)
        assert len(rows) == 4
        assert all(r["session_id"] == "sess-e2e" for r in rows)
        assert all(r["firmware_version"] == "mindmitra-esp32-v0.1" for r in rows)
        assert all(r["device"] == "ESP32-S3" for r in rows)
        assert all(r["received_at_utc"] for r in rows)

        errors = read_csv(store.errors_path)
        assert len(errors) == 1
        assert errors[0]["status"] == "wrong_field_count"

    def test_timestamps_are_utc_iso(self, tmp_path):
        source = IterableSource(
            ["1,2,3,4,5,6,7,8,9,10,11\n"]
        )
        store = RawCsvStore(str(tmp_path), "sess-ts")
        summary = IngestionCollector(
            source, store, session_id="sess-ts"
        ).run()
        rows = read_csv(store.readings_path)
        assert summary.valid_rows == 1
        ts = rows[0]["received_at_utc"]
        assert ts.endswith("+00:00")

    def test_max_valid_stops_collection(self, tmp_path):
        lines = ["1,2,3,4,5,6,7,8,9,10,11\n"] * 50
        store = RawCsvStore(str(tmp_path), "sess-max")
        summary = IngestionCollector(
            IterableSource(lines), store, session_id="sess-max", max_valid=5
        ).run()
        assert summary.valid_rows == 5
        assert len(read_csv(store.readings_path)) == 5

    def test_malformed_rows_are_logged(self, tmp_path):
        lines = [
            "1,2,3,4,5,6,7,8,9,10,11\n",
            "1,2,notnum,4,5,6,7,8,9,10,11\n",
        ]
        store = RawCsvStore(str(tmp_path), "sess-bad")
        summary = IngestionCollector(
            IterableSource(lines), store, session_id="sess-bad"
        ).run()
        assert summary.malformed_rows == 1
        assert summary.valid_rows == 1
        errors = read_csv(store.errors_path)
        assert errors[0]["status"] == "malformed"


class TestSessionId:
    def test_new_session_id_unique(self):
        assert new_session_id() != new_session_id()

    def test_new_session_id_prefix(self):
        assert new_session_id(prefix="mind").startswith("mind")
