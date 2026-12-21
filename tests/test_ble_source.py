"""Wireless BLE transport: same 11-field lines as USB serial."""

from pathlib import Path

import pytest

from app.sensors.capture import STATUS_OK, BleCapture
from app.sensors.sources import BleSource, LineAssembler, open_source

VALID_LINE = "1000,118000,70,500,0,0,9.81,0,0,0,9.81"
FIRMWARE_CONFIG = (
    Path(__file__).resolve().parents[1]
    / "firmware"
    / "esp32_s3_mindmitra"
    / "config.h"
)


class FakeChunks:
    """Yields BLE notification payloads, then times out."""

    def __init__(self, chunks):
        self._chunks = list(chunks)
        self.closed = False

    def read(self, timeout):
        if self._chunks:
            return self._chunks.pop(0)
        return b""

    def close(self):
        self.closed = True

    def write(self, data):
        self.written = getattr(self, "written", b"") + data
        return len(data)


def test_split_notifications_become_one_csv_line():
    assembler = LineAssembler()
    assert assembler.feed(b"1000,118000,70,") == []
    assert assembler.feed(b"500,0,0,9.81,0,0,0,9.81\n") == [VALID_LINE + "\n"]


def test_two_lines_in_one_notification_are_kept_apart():
    assembler = LineAssembler()
    lines = assembler.feed(
        b"# info boot\n" + VALID_LINE.encode("ascii") + b"\n"
    )
    assert lines == ["# info boot\n", VALID_LINE + "\n"]


def test_ble_source_returns_a_complete_line_from_split_chunks():
    source = BleSource(
        chunk_reader=FakeChunks(
            [b"1000,118000,", b"70,500,0,0,9.81,0,0,0,9.81\n"]
        )
    )
    assert source.readline() == VALID_LINE + "\n"
    source.close()


def test_ble_source_times_out_with_an_empty_string():
    source = BleSource(chunk_reader=FakeChunks([]), timeout=0.01)
    assert source.readline() == ""
    source.close()


def test_ble_source_writes_a_vibrate_command():
    chunks = FakeChunks([])
    source = BleSource(chunk_reader=chunks)
    source.write_line("VIBRATE")
    assert chunks.written == b"VIBRATE\n"
    source.close()


def test_ble_capture_accepts_a_contract_row_from_wireless_chunks():
    capture = BleCapture(
        source_factory=lambda: BleSource(
            chunk_reader=FakeChunks([VALID_LINE.encode("ascii") + b"\n"])
        )
    )
    result = capture.capture(session_id="ble-1", window_seconds=0.2)
    assert result.status == STATUS_OK
    assert len(result.readings) == 1
    assert result.readings[0].ir == 118000
    assert result.source_label.startswith("ESP32 BLE")


def test_open_source_builds_a_ble_reader():
    source = open_source(
        "ble",
        chunk_reader=FakeChunks([VALID_LINE.encode("ascii") + b"\n"]),
    )
    assert isinstance(source, BleSource)
    assert source.readline() == VALID_LINE + "\n"
    source.close()


def test_firmware_advertises_the_mindmitra_ble_name():
    text = FIRMWARE_CONFIG.read_text(encoding="utf-8")
    assert '#define MINDMITRA_BLE_NAME "MindMitra"' in text
    assert "6E400001-B5A3-F393-E0A9-E50E24DCCA9E" in text
    assert "6E400003-B5A3-F393-E0A9-E50E24DCCA9E" in text
    assert "6E400002-B5A3-F393-E0A9-E50E24DCCA9E" in text


def test_firmware_accepts_a_vibrate_command():
    firmware = FIRMWARE_CONFIG.parent
    config = (firmware / "config.h").read_text(encoding="utf-8")
    link = (firmware / "link.cpp").read_text(encoding="utf-8")
    assert "VIBRATE_PIN" in config
    assert "VIBRATE" in link
    assert "BLECharacteristicCallbacks" in link


def test_unknown_open_source_still_raises():
    with pytest.raises(ValueError):
        open_source("wireless-mystery")
