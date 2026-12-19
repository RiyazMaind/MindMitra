"""Borrow the serial port from the live reader for one guided window.

The dashboard's live view keeps the ESP32 port open. A guided pre or post
window has to pause that reader, capture, and resume it. A simulator
sidebar choice yields no device source, so the session service keeps its
simulator default.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator, Optional, Protocol

from app.sensors.capture import BleCapture, CaptureSource, SerialCapture


class PortGate(Protocol):
    """Something that can release and reclaim the serial port."""

    def pause(self) -> None:
        """Close the live reader and do not open the port again."""

    def resume(self) -> None:
        """Allow the live reader to open the port again."""


class WindowSourceChanged(Exception):
    """The post window would not come from the same place as the pre window."""

    def __init__(self, started_on_device: bool) -> None:
        self.started_on_device = started_on_device
        if started_on_device:
            message = (
                "This session started on the wrist device. "
                "Choose Wireless (BLE) or Serial (ESP32) in the sidebar "
                "before logging the result."
            )
        else:
            message = (
                "This session started on the simulator. "
                "Choose Simulator (demo) in the sidebar before logging the result."
            )
        super().__init__(message)


@contextmanager
def guided_device_window(
    choice: str,
    *,
    port: str,
    baud_rate: int,
    gate: Optional[PortGate] = None,
) -> Iterator[Optional[CaptureSource]]:
    """Yield a device capture for a serial or BLE choice, or None for the simulator."""
    if choice not in ("serial", "ble"):
        yield None
        return
    if gate is not None:
        gate.pause()
    try:
        if choice == "ble":
            yield BleCapture()
        else:
            yield SerialCapture(port, baud_rate=baud_rate)
    finally:
        if gate is not None:
            gate.resume()


def require_same_source(
    started_on_device: bool,
    source: Optional[CaptureSource],
) -> Optional[CaptureSource]:
    """Return ``source`` when it matches the pre window's origin."""
    if started_on_device != (source is not None):
        raise WindowSourceChanged(started_on_device)
    return source
