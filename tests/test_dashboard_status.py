"""Student-facing connection messages for the live dashboard."""

from app.config import MOVEMENT
from app.dashboard.status import (
    break_reminder_text,
    connection_status,
    friendly_link_error,
    render_connection_status,
)


def test_bluetooth_off_asks_to_turn_the_radio_on():
    message = friendly_link_error(
        "BleakBluetoothNotAvailableError: ('Bluetooth radio is not powered on. "
        "Turn on Bluetooth and try again.', "
        "<BleakBluetoothNotAvailableReason.POWERED_OFF: 3>)"
    )
    assert message == (
        "Turn on Bluetooth on this laptop, then keep the wearable nearby."
    )
    assert "Bleak" not in message
    assert "POWERED_OFF" not in message


def test_missing_wearable_asks_to_power_it_and_keep_it_near():
    message = friendly_link_error(
        "TimeoutError: Bluetooth device 'MindMitra' was not found. "
        "Power the wearable, keep it near the laptop, and try again."
    )
    assert message == (
        "The wearable was not found. Power it on and keep it near the laptop."
    )


def test_unknown_link_error_stays_plain():
    message = friendly_link_error("RuntimeError: adapter exploded")
    assert message == "The wearable is not connected yet."
    assert "RuntimeError" not in message


def test_capture_failure_hides_the_bluetooth_exception():
    message = friendly_link_error(
        "Capture failed (error): BleakBluetoothNotAvailableError: "
        "('Bluetooth radio is not powered on. Turn on Bluetooth and try again.', "
        "<BleakBluetoothNotAvailableReason.POWERED_OFF: 3>)"
    )
    assert message == (
        "Turn on Bluetooth on this laptop, then keep the wearable nearby."
    )


def test_live_stream_shows_connected():
    view = connection_status(
        {
            "status": "Live from MindMitra over Bluetooth.",
            "error": None,
            "last_line_ago": 0.4,
            "rate": 24.8,
        },
        source_kind="ble",
    )
    assert view.label == "Connected"
    assert view.tone == "live"
    assert "Bluetooth" in view.detail
    html = render_connection_status(view)
    assert "Connected" in html
    assert "mm-link-live" in html


def test_waiting_for_first_line_shows_connecting():
    view = connection_status(
        {
            "status": "Connecting to MindMitra over Bluetooth...",
            "error": None,
            "last_line_ago": None,
            "rate": 0.0,
        },
        source_kind="ble",
    )
    assert view.label == "Connecting"
    assert view.tone == "wait"


def test_link_error_shows_not_connected():
    view = connection_status(
        {
            "status": "Bluetooth error; retrying in 3s",
            "error": "TimeoutError: Bluetooth device 'MindMitra' was not found.",
            "last_line_ago": None,
            "rate": 0.0,
        },
        source_kind="ble",
    )
    assert view.label == "Not connected"
    assert view.tone == "lost"
    assert "wearable was not found" in view.detail


def test_quiet_stream_shows_connection_lost():
    view = connection_status(
        {
            "status": "No data; reconnecting over Bluetooth...",
            "error": None,
            "last_line_ago": 12.0,
            "rate": 0.0,
        },
        source_kind="ble",
    )
    assert view.label == "Connection lost"
    assert view.tone == "lost"


def test_break_reminder_says_sitting_for_a_long_time():
    assert break_reminder_text(reminder_fired=False) is None
    assert break_reminder_text(reminder_fired=True) == "Sitting for a long time"


def test_break_reminder_defaults_to_two_minutes_for_testing():
    assert MOVEMENT["break_reminder_seconds"] == 120.0

