"""Student-facing connection messages for the live dashboard."""

from app.dashboard.status import friendly_link_error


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
