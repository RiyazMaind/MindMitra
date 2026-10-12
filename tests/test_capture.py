"""Tests for windowed capture sources (simulator and real serial)."""

from datetime import timezone

import pytest

from app.sensors.capture import (
    STATUS_CLOSED,
    STATUS_EMPTY,
    STATUS_ERROR,
    STATUS_OK,
    CaptureResult,
    SerialCapture,
    SimulatorCapture,
    capture_readings,
    list_serial_ports,
)
from app.sensors.sources import IterableSource

VALID_LINE = "1000,118000,70,500,0,0,9.81,0,0,0,9.81"
HEADER = "time_ms,ir,bpm,gsr_adc,ax,ay,az,gx,gy,gz,accel_magnitude"


class FakeSerial:
    """Minimal pyserial stand-in."""

    def __init__(self, lines):
        self._lines = list(lines)
        self.closed = False

    def readline(self):
        if self._lines:
            return self._lines.pop(0)
        return b""

    def close(self):
        self.closed = True


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def advance(self, dt):
        self.t += dt


class TickingSource:
    """Advances a fake clock on every read, then yields a line or None."""

    def __init__(self, clock, lines):
        self._clock = clock
        self._lines = list(lines)
        self.closed = False

    def readline(self):
        self._clock.advance(1.0)
        if self._lines:
            return self._lines.pop(0)
        return None

    def close(self):
        self.closed = True


class ExplodingSource:
    def __init__(self):
        self._calls = 0
        self.closed = False

    def readline(self):
        self._calls += 1
        if self._calls == 1:
            return VALID_LINE + "\n"
        raise OSError("serial device disconnected")

    def close(self):
        self.closed = True


# ── capture_readings ─────────────────────────────────────────────────


def test_capture_parses_valid_and_counts_invalid():
    lines = [
        VALID_LINE + "\n",
        HEADER + "\n",              # header
        "DEBUG: warming up\n",      # skipped
        "1,2,3,4,5,6,7,8,9,10,11\n",
        "1,2\n",                    # wrong field count
        "1,2,notnum,4,5,6,7,8,9,10,11\n",  # malformed
    ]
    result = capture_readings(IterableSource(lines), session_id="s", max_samples=10)
    assert result.status == STATUS_CLOSED
    assert result.ok  # a usable partial window was still captured
    assert result.valid_rows == 2
    assert result.header_lines == 1
    assert result.skipped_lines == 1
    assert result.wrong_field_count == 1
    assert result.malformed_rows == 1
    assert result.total_lines == 6


def test_capture_stamps_metadata():
    result = capture_readings(
        IterableSource([VALID_LINE + "\n"]),
        session_id="sess-1",
        max_samples=1,
        device="ESP32-S3",
        firmware_version="fw-1",
    )
    reading = result.readings[0]
    assert reading.session_id == "sess-1"
    assert reading.device == "ESP32-S3"
    assert reading.firmware_version == "fw-1"
    assert reading.received_at_utc.tzinfo is not None
    assert reading.bpm == 70.0
    assert reading.gsr_adc == 500


def test_capture_stops_at_max_samples():
    result = capture_readings(
        IterableSource([VALID_LINE + "\n"] * 20), session_id="s", max_samples=3
    )
    assert len(result.readings) == 3
    assert result.valid_rows == 3


def test_capture_stops_after_duration():
    clock = FakeClock()
    source = TickingSource(clock, [VALID_LINE + "\n"] * 20)
    result = capture_readings(
        source, session_id="s", duration_seconds=3.0, clock=clock
    )
    assert len(result.readings) == 3
    assert source.closed


def test_capture_reports_closed_source():
    source = IterableSource([VALID_LINE + "\n"])
    result = capture_readings(source, session_id="s", max_samples=5)
    assert result.status == STATUS_CLOSED
    assert result.valid_rows == 1


def test_capture_reports_empty_source():
    result = capture_readings(IterableSource([]), session_id="s", max_samples=5)
    assert result.status == STATUS_EMPTY
    assert result.readings == []


def test_capture_keeps_partial_window_on_transport_error():
    result = capture_readings(ExplodingSource(), session_id="s", max_samples=5)
    assert result.status == STATUS_ERROR
    assert result.valid_rows == 1
    assert "OSError" in result.error


def test_capture_closes_source_on_completion():
    source = IterableSource([VALID_LINE + "\n"])
    capture_readings(source, session_id="s", max_samples=1)
    assert source.readline() is None


def test_capture_requires_a_stop_condition():
    with pytest.raises(ValueError):
        capture_readings(IterableSource([]), session_id="s")


# ── SimulatorCapture ─────────────────────────────────────────────────


def test_simulator_capture_returns_contract_readings():
    capture = SimulatorCapture("baseline", sampling_rate_hz=10, seed=7)
    result = capture.capture(session_id="s", window_seconds=2.0)
    assert result.ok
    assert result.valid_rows == 20
    assert result.device == "Simulator"
    assert result.readings[0].session_id == "s"
    assert result.readings[0].bpm is not None


def test_simulator_capture_is_labeled():
    capture = SimulatorCapture("elevated")
    assert "elevated" in capture.label


# ── SerialCapture ────────────────────────────────────────────────────


def test_serial_capture_reads_expected_samples():
    capture = SerialCapture(
        "COM_TEST",
        sampling_rate_hz=5,
        serial_factory=lambda **kw: FakeSerial([VALID_LINE + "\n"] * 20),
    )
    result = capture.capture(session_id="s", window_seconds=1.0)
    assert result.status == STATUS_OK
    assert result.valid_rows == 5
    assert result.device == "ESP32-S3"
    assert "COM_TEST" in result.source_label


def test_serial_capture_handles_open_failure():
    def raising_factory(**kwargs):
        raise RuntimeError("could not open port COM99")

    capture = SerialCapture("COM99", serial_factory=raising_factory)
    result = capture.capture(session_id="s", window_seconds=1.0)
    assert result.status == STATUS_ERROR
    assert result.readings == []
    assert "COM99" in (result.error or "")


def test_serial_capture_filters_garbage():
    lines = ["boot ok\n", VALID_LINE + "\n", "1,2\n"] * 10
    capture = SerialCapture(
        "COM_TEST",
        sampling_rate_hz=5,
        serial_factory=lambda **kw: FakeSerial(lines),
    )
    result = capture.capture(session_id="s", window_seconds=1.0)
    assert result.valid_rows == 5
    assert result.skipped_lines >= 1
    assert result.wrong_field_count >= 1


def test_serial_capture_uses_source_factory():
    def factory():
        return IterableSource([VALID_LINE + "\n"] * 4)

    capture = SerialCapture("COM_TEST", sampling_rate_hz=5, source_factory=factory)
    result = capture.capture(session_id="s", window_seconds=1.0)
    assert result.valid_rows == 4


# ── helpers ──────────────────────────────────────────────────────────


def test_list_serial_ports_returns_list_without_raising():
    ports = list_serial_ports()
    assert isinstance(ports, list)
