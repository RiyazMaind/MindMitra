"""Windowed capture sources for the dashboard.

A *capture source* returns one window of accepted
:class:`~app.sensors.parser.RawReading` objects, either from the simulator
or from a real ESP32 over USB serial.  Both paths feed the exact same
11-field contract (``app.sensors.contract``) and the same downstream
quality/feature/response pipeline, so switching source changes only where
the bytes come from.

Design rules:

    - Real serial data is parsed by the existing ``parse_line``; no values
      are invented and no provisional simulation conversion is applied to
      hardware readings.
    - Malformed, non-finite, and missing readings are handled by the parser
      and quality layers (null + flag), never substituted with zeros.
    - Connection problems (port missing/busy, device unplugged mid-window)
      are reported as a status, and any partial window is still returned.
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, List, Optional, Tuple

from app.sensors.collector import new_session_id
from app.sensors.parser import ParseStatus, RawReading, parse_line
from app.sensors.simulated import simulate_raw_readings
from app.sensors.sources import BleSource, SerialSource

# Capture outcomes.
STATUS_OK = "ok"           # window captured with at least one sample
STATUS_EMPTY = "empty"     # source produced no usable samples
STATUS_CLOSED = "closed"   # source ended/closed before a full window
STATUS_ERROR = "error"     # transport/parse exception

DEFAULT_SAMPLING_RATE_HZ = 25


@dataclass
class CaptureResult:
    """Accepted readings plus diagnostics for one capture window."""

    readings: List[RawReading] = field(default_factory=list)
    status: str = STATUS_OK
    source_label: str = ""
    device: Optional[str] = None
    error: Optional[str] = None
    total_lines: int = 0
    valid_rows: int = 0
    skipped_lines: int = 0
    header_lines: int = 0
    wrong_field_count: int = 0
    malformed_rows: int = 0

    @property
    def rejected_rows(self) -> int:
        return self.wrong_field_count + self.malformed_rows

    @property
    def ok(self) -> bool:
        """A usable window: some readings were captured, without a transport error."""
        return self.status != STATUS_ERROR and bool(self.readings)

    def summary(self) -> dict:
        return {
            "status": self.status,
            "source": self.source_label,
            "device": self.device,
            "readings": len(self.readings),
            "total_lines": self.total_lines,
            "valid_rows": self.valid_rows,
            "skipped_lines": self.skipped_lines,
            "header_lines": self.header_lines,
            "wrong_field_count": self.wrong_field_count,
            "malformed_rows": self.malformed_rows,
            "error": self.error,
        }


class CaptureError(RuntimeError):
    """Raised when a capture produced no usable readings."""

    def __init__(self, result: CaptureResult) -> None:
        self.result = result
        detail = result.error or "no usable readings"
        super().__init__(f"Capture failed ({result.status}): {detail}")


class CaptureSource(ABC):
    """Strategy interface for obtaining one window of readings."""

    label: str = "capture"
    device: Optional[str] = None

    @abstractmethod
    def capture(
        self,
        *,
        session_id: str,
        window_seconds: float,
        device: Optional[str] = None,
        firmware_version: Optional[str] = None,
    ) -> CaptureResult:
        """Return one window of accepted readings plus diagnostics."""


class SimulatorCapture(CaptureSource):
    """Capture from the synthetic simulator (default, no hardware needed)."""

    def __init__(
        self,
        scenario: str = "normal",
        *,
        sampling_rate_hz: int = DEFAULT_SAMPLING_RATE_HZ,
        seed: Optional[int] = None,
        device: str = "Simulator",
        firmware_version: Optional[str] = None,
    ) -> None:
        self.scenario = scenario
        self.sampling_rate_hz = sampling_rate_hz
        self.seed = seed
        self.device = device
        self.firmware_version = firmware_version
        self.label = f"Simulator ({scenario})"

    def capture(
        self,
        *,
        session_id: str,
        window_seconds: float,
        device: Optional[str] = None,
        firmware_version: Optional[str] = None,
    ) -> CaptureResult:
        readings = simulate_raw_readings(
            self.scenario,
            duration_seconds=window_seconds,
            sampling_rate_hz=self.sampling_rate_hz,
            seed=self.seed,
            session_id=session_id,
            device=device or self.device,
            firmware_version=firmware_version or self.firmware_version,
        )
        status = STATUS_OK if readings else STATUS_EMPTY
        return CaptureResult(
            readings=readings,
            status=status,
            source_label=self.label,
            device=device or self.device,
            total_lines=len(readings),
            valid_rows=len(readings),
        )


def capture_readings(
    source,
    *,
    session_id: str = "",
    max_samples: Optional[int] = None,
    duration_seconds: Optional[float] = None,
    device: Optional[str] = None,
    firmware_version: Optional[str] = None,
    clock: Callable[[], float] = time.monotonic,
) -> CaptureResult:
    """Read and parse a window of readings from a ``ReadingSource``.

    Stops after ``max_samples`` accepted readings or ``duration_seconds``
    wall-clock time, whichever comes first.  Exceptions from the transport
    are captured as ``STATUS_ERROR`` and any readings gathered so far are
    returned.  The source is always closed.
    """
    if max_samples is None and duration_seconds is None:
        raise ValueError("set max_samples and/or duration_seconds")

    readings: List[RawReading] = []
    counts = {"total": 0, "skipped": 0, "header": 0, "wrong": 0, "malformed": 0}
    status = STATUS_OK
    error: Optional[str] = None
    started = clock()

    try:
        while True:
            if max_samples is not None and len(readings) >= max_samples:
                break
            if duration_seconds is not None and (clock() - started) >= duration_seconds:
                break

            line = source.readline()
            if line is None:
                status = STATUS_CLOSED if readings else STATUS_EMPTY
                break
            if line == "":
                continue

            counts["total"] += 1
            outcome = parse_line(
                line,
                received_at_utc=datetime.now(timezone.utc),
                session_id=session_id,
                firmware_version=firmware_version,
                device=device,
            )
            if outcome.status == ParseStatus.OK:
                readings.append(outcome.reading)
            elif outcome.status == ParseStatus.HEADER:
                counts["header"] += 1
            elif outcome.status == ParseStatus.SKIPPED:
                counts["skipped"] += 1
            elif outcome.status == ParseStatus.WRONG_FIELD_COUNT:
                counts["wrong"] += 1
            else:
                counts["malformed"] += 1
    except Exception as exc:  # transport failure: report, keep partial window
        status = STATUS_ERROR
        error = f"{type(exc).__name__}: {exc}"
    finally:
        try:
            source.close()
        except Exception:
            pass

    if status == STATUS_OK and not readings:
        status = STATUS_EMPTY

    return CaptureResult(
        readings=readings,
        status=status,
        device=device,
        error=error,
        total_lines=counts["total"],
        valid_rows=len(readings),
        skipped_lines=counts["skipped"],
        header_lines=counts["header"],
        wrong_field_count=counts["wrong"],
        malformed_rows=counts["malformed"],
    )


class SerialCapture(CaptureSource):
    """Capture real ESP32 readings over USB serial.

    Reads for ``window_seconds`` or until ``window_seconds *
    sampling_rate_hz`` accepted rows arrive.  ``serial_factory`` and
    ``source_factory`` are injectable so the path can be tested without
    hardware.
    """

    def __init__(
        self,
        port: str,
        *,
        baud_rate: int = 115200,
        timeout: float = 1.0,
        sampling_rate_hz: int = DEFAULT_SAMPLING_RATE_HZ,
        serial_factory=None,
        source_factory=None,
        device: str = "ESP32-S3",
        firmware_version: Optional[str] = None,
    ) -> None:
        self.port = port
        self.baud_rate = baud_rate
        self.timeout = timeout
        self.sampling_rate_hz = sampling_rate_hz
        self._serial_factory = serial_factory
        self._source_factory = source_factory
        self.device = device
        self.firmware_version = firmware_version
        self.label = f"ESP32 serial ({port})"

    def _make_source(self):
        if self._source_factory is not None:
            return self._source_factory()
        return SerialSource(
            self.port,
            baud_rate=self.baud_rate,
            timeout=self.timeout,
            serial_factory=self._serial_factory,
        )

    def capture(
        self,
        *,
        session_id: str,
        window_seconds: float,
        device: Optional[str] = None,
        firmware_version: Optional[str] = None,
    ) -> CaptureResult:
        max_samples = max(1, int(round(window_seconds * self.sampling_rate_hz)))
        result = capture_readings(
            self._make_source(),
            session_id=session_id or new_session_id(),
            max_samples=max_samples,
            duration_seconds=window_seconds,
            device=device or self.device,
            firmware_version=firmware_version or self.firmware_version,
        )
        result.source_label = self.label
        return result


class BleCapture(CaptureSource):
    """Capture real ESP32 readings over Bluetooth Low Energy."""

    def __init__(
        self,
        *,
        timeout: float = 1.0,
        sampling_rate_hz: int = DEFAULT_SAMPLING_RATE_HZ,
        source_factory=None,
        device: str = "ESP32-S3",
        firmware_version: Optional[str] = None,
        device_name: str = "MindMitra",
        address: Optional[str] = None,
    ) -> None:
        self.timeout = timeout
        self.sampling_rate_hz = sampling_rate_hz
        self._source_factory = source_factory
        self.device = device
        self.firmware_version = firmware_version
        self.device_name = device_name
        self.address = address
        self.label = f"ESP32 BLE ({device_name})"

    def _make_source(self):
        if self._source_factory is not None:
            return self._source_factory()
        return BleSource(
            device_name=self.device_name,
            address=self.address,
            timeout=self.timeout,
        )

    def capture(
        self,
        *,
        session_id: str,
        window_seconds: float,
        device: Optional[str] = None,
        firmware_version: Optional[str] = None,
    ) -> CaptureResult:
        max_samples = max(1, int(round(window_seconds * self.sampling_rate_hz)))
        result = capture_readings(
            self._make_source(),
            session_id=session_id or new_session_id(),
            max_samples=max_samples,
            duration_seconds=window_seconds,
            device=device or self.device,
            firmware_version=firmware_version or self.firmware_version,
        )
        result.source_label = self.label
        return result


def list_serial_ports() -> List[Tuple[str, str]]:
    """Return ``(device, description)`` pairs for available serial ports.

    Returns an empty list (rather than raising) when PySerial is not
    installed or the platform cannot enumerate ports.
    """
    try:
        from serial.tools import list_ports
    except ImportError:
        return []
    try:
        return [
            (port.device, port.description or port.device)
            for port in list_ports.comports()
        ]
    except Exception:
        return []
