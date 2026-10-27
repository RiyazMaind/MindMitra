"""
Tests for the ESP32-S3 firmware's serial output vs the host contract.

These tests do not require hardware.  They:

1. Guard the firmware header string against drift from the Python contract.
2. Parse a representative firmware capture fixture (including `#`
   diagnostics, `nan` motion fields, malformed and short rows).
3. Drive the real ingestion/collector path and `SerialCapture` over the
   same stream.

The fixture is synthetic until a real capture is added; see
firmware/esp32_s3_mindmitra/README.md ("Capture a real sample").
"""

import os
from pathlib import Path

from app.processing.quality import assess_readings
from app.sensors.capture import STATUS_OK, SerialCapture
from app.sensors.collector import IngestionCollector
from app.sensors.contract import HEADER_ROW
from app.sensors.parser import ParseStatus, parse_line
from app.sensors.sources import FileSource, IterableSource
from app.sensors.storage import RawCsvStore

FIXTURE = os.path.join(
    os.path.dirname(__file__), "fixtures", "esp32_s3_mindmitra_sample.csv"
)
REAL_FIXTURE = os.path.join(
    os.path.dirname(__file__),
    "fixtures",
    "esp32_s3_mindmitra_real_20261026.csv",
)
FIRMWARE_CONFIG = (
    Path(__file__).resolve().parents[1]
    / "firmware"
    / "esp32_s3_mindmitra"
    / "config.h"
)


def _fixture_lines():
    with open(FIXTURE, "r", encoding="utf-8") as handle:
        return handle.readlines()


def _real_fixture_lines():
    with open(REAL_FIXTURE, "r", encoding="utf-8") as handle:
        return handle.readlines()


# ── Contract drift guard ─────────────────────────────────────────────


def test_firmware_header_matches_contract():
    """The firmware's CSV header must equal the Python contract header."""
    assert HEADER_ROW in FIRMWARE_CONFIG.read_text(encoding="utf-8")


# ── Parser over the firmware fixture ─────────────────────────────────


def test_fixture_parses_with_expected_status_counts():
    counts = {}
    for line in _fixture_lines():
        status = parse_line(line).status
        counts[status] = counts.get(status, 0) + 1

    assert counts[ParseStatus.OK] == 5
    assert counts[ParseStatus.HEADER] == 1
    assert counts[ParseStatus.SKIPPED] == 9  # '#' diagnostics
    assert counts[ParseStatus.MALFORMED] == 1
    assert counts[ParseStatus.WRONG_FIELD_COUNT] == 1


def test_nan_motion_row_keeps_values_null_not_zero():
    nan_row = (
        "160,118900,0,510,nan,nan,nan,nan,nan,nan,nan"
    )
    outcome = parse_line(nan_row)
    assert outcome.status == ParseStatus.OK
    reading = outcome.reading
    assert reading.ir == 118900
    assert reading.gsr_adc == 510
    assert reading.ax is None
    assert reading.accel_magnitude is None
    assert any(f.startswith("non_finite:") for f in reading.quality_flags)

    quality = assess_readings([reading]).readings[0]
    assert not quality.passed
    assert "missing:ax" in quality.flags


def test_diagnostic_lines_are_never_data():
    for line in _fixture_lines():
        if line.lstrip().startswith("#"):
            outcome = parse_line(line)
            assert outcome.status == ParseStatus.SKIPPED
            assert outcome.reading is None


# ── Real captured fixture (flashed ESP32-S3, COM6, 2026-10-26) ────────


def test_real_capture_fixture_matches_contract():
    """A real device capture must match the host contract exactly."""
    lines = _real_fixture_lines()
    counts = {}
    data_lines = []
    header_lines = []
    for line in lines:
        outcome = parse_line(line)
        counts[outcome.status] = counts.get(outcome.status, 0) + 1
        if outcome.status == ParseStatus.OK:
            data_lines.append(line)
        elif outcome.status == ParseStatus.HEADER:
            header_lines.append(line)

    assert counts[ParseStatus.OK] == 10
    assert counts[ParseStatus.HEADER] == 1
    assert counts[ParseStatus.SKIPPED] == 10  # boot/status/heartbeat diagnostics
    assert counts.get(ParseStatus.MALFORMED, 0) == 0
    assert counts.get(ParseStatus.WRONG_FIELD_COUNT, 0) == 0

    assert header_lines[0].rstrip("\r\n") == HEADER_ROW
    assert all(len(line.rstrip("\r\n").split(",")) == 11 for line in data_lines)

    bpm_values = [float(line.split(",")[2]) for line in data_lines]
    assert any(value == 0 for value in bpm_values)  # beat-estimator warm-up
    assert any(value > 0 for value in bpm_values)   # genuine beat estimate

    text = "".join(lines)
    assert "# firmware=esp32-s3-mindmitra-0.1.0 contract=esp32-11field-v1" in text
    assert "# sensor max30102=ok mpu6050=ok whoami=0x70 gsr=ok" in text


# ── Ingestion / collector over the firmware fixture ──────────────────


def test_collector_counts_firmware_stream(tmp_path):
    collector = IngestionCollector(
        FileSource(FIXTURE),
        RawCsvStore(str(tmp_path), "fw-session"),
        session_id="fw-session",
        firmware_version="esp32-s3-mindmitra-0.1.0",
        device="ESP32-S3",
    )
    summary = collector.run()

    assert summary.valid_rows == 5
    assert summary.header_lines == 1
    assert summary.skipped_lines == 9
    assert summary.wrong_field_count == 1
    assert summary.malformed_rows == 1
    assert summary.rejected_rows == 2


def test_collector_replays_old_collector_output(tmp_path):
    """A CSV written by the original collector (all-float columns) replays."""
    old_csv = tmp_path / "mindmitra_old.csv"
    old_csv.write_text(
        "time_ms,ir,bpm,gsr_adc,ax,ay,az,gx,gy,gz,accel_magnitude\n"
        "40.0,118213.0,68.5,501.0,-0.40,-4.11,9.24,0.071,0.143,-0.044,10.13\n"
        "80.0,118450.0,68.9,505.0,-0.38,-4.09,9.21,0.070,0.140,-0.045,10.10\n",
        encoding="utf-8",
    )
    collector = IngestionCollector(
        FileSource(str(old_csv)),
        RawCsvStore(str(tmp_path), "old-session"),
        session_id="old-session",
        device="ESP32-S3",
    )
    summary = collector.run()

    assert summary.valid_rows == 2
    assert summary.header_lines == 1
    assert summary.malformed_rows == 0
    assert summary.wrong_field_count == 0


# ── SerialCapture over the firmware stream (fake port) ───────────────


class _FakeSerial:
    def __init__(self, lines):
        self._lines = list(lines)
        self.closed = False

    def readline(self):
        return self._lines.pop(0) if self._lines else b""

    def close(self):
        self.closed = True


def test_serial_capture_consumes_firmware_stream():
    lines = _fixture_lines()
    capture = SerialCapture(
        "COM_TEST",
        sampling_rate_hz=5,
        serial_factory=lambda **kw: _FakeSerial(lines),
    )
    result = capture.capture(session_id="fw", window_seconds=1.0)

    assert result.status == STATUS_OK
    assert len(result.readings) == 5
    assert result.device == "ESP32-S3"
    assert result.skipped_lines >= 1  # diagnostics were skipped, not fatal


def test_serial_capture_stores_nan_row_as_null():
    lines = ["time_ms,ir,bpm,gsr_adc,ax,ay,az,gx,gy,gz,accel_magnitude\n",
             "160,118900,0,510,nan,nan,nan,nan,nan,nan,nan\n"]
    capture = SerialCapture(
        "COM_TEST",
        sampling_rate_hz=5,
        serial_factory=lambda **kw: _FakeSerial(lines),
    )
    result = capture.capture(session_id="fw", window_seconds=1.0)
    assert len(result.readings) == 1
    assert result.readings[0].accel_magnitude is None


# ── Source iteration sanity ──────────────────────────────────────────


def test_iterable_source_yields_all_non_empty_lines():
    lines = _fixture_lines()
    yielded = list(IterableSource(lines))
    assert len(yielded) == len(lines)
