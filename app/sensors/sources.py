"""
MindMitra - Reading Sources (transport layer)
==============================================
Isolates where sensor lines come from so the ingestion pipeline does not
care whether data arrives over USB serial, a recorded file, or an
in-memory iterable.

The ESP32 currently streams CSV over USB serial (PySerial).  Keeping the
transport behind this interface lets USB be replaced by BLE later without
touching the parser, storage, or collector.
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Iterable, Iterator, Optional


class ReadingSource(ABC):
    """
    A source of raw text lines.

    Implementations return the next line, an empty string when a read
    timed out, or ``None`` when the source is exhausted or closed.
    """

    @abstractmethod
    def readline(self) -> Optional[str]:
        """Return the next line, ``""`` on timeout, or ``None`` when done."""

    def close(self) -> None:
        """Release any underlying resource.  Safe to call more than once."""

    def __enter__(self) -> "ReadingSource":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    def __iter__(self) -> Iterator[str]:
        """Yield non-empty lines until the source is exhausted."""
        while True:
            line = self.readline()
            if line is None:
                return
            if line == "":
                continue
            yield line


class IterableSource(ReadingSource):
    """Replays lines from any iterable (used for tests and offline work)."""

    def __init__(self, lines: Iterable[str]) -> None:
        self._iterator = iter(lines)
        self._closed = False

    def readline(self) -> Optional[str]:
        if self._closed:
            return None
        try:
            return next(self._iterator)
        except StopIteration:
            return None

    def close(self) -> None:
        self._closed = True


class FileSource(ReadingSource):
    """Reads raw lines from a recorded CSV/text file for replay."""

    def __init__(self, path: str, encoding: str = "utf-8") -> None:
        self.path = path
        self._encoding = encoding
        self._handle = None

    def _ensure_open(self) -> None:
        if self._handle is None:
            self._handle = open(self.path, "r", encoding=self._encoding, newline="")

    def readline(self) -> Optional[str]:
        if self._handle is not None and self._handle.closed:
            return None
        self._ensure_open()
        line = self._handle.readline()
        return line if line != "" else None

    def close(self) -> None:
        if self._handle is not None:
            self._handle.close()

    def __enter__(self) -> "FileSource":
        self._ensure_open()
        return self


class SerialSource(ReadingSource):
    """
    Reads lines from an ESP32 over USB serial using PySerial.

    PySerial is imported lazily so offline code paths never require it,
    and ``serial_factory`` can be injected for tests.
    """

    def __init__(
        self,
        port: str,
        baud_rate: int = 115200,
        timeout: float = 1.0,
        *,
        serial_factory=None,
        encoding: str = "utf-8",
        errors: str = "replace",
    ) -> None:
        self.port = port
        self.baud_rate = baud_rate
        self.timeout = timeout
        self._serial_factory = serial_factory
        self._encoding = encoding
        self._errors = errors
        self._serial = None
        self._closed = False

    def _ensure_open(self) -> None:
        if self._serial is not None:
            return
        if self._serial_factory is not None:
            self._serial = self._serial_factory(
                port=self.port, baudrate=self.baud_rate, timeout=self.timeout
            )
        else:
            import serial  # imported late: only needed for real hardware

            self._serial = serial.Serial(
                port=self.port, baudrate=self.baud_rate, timeout=self.timeout
            )

    def readline(self) -> Optional[str]:
        if self._closed:
            return None
        self._ensure_open()
        raw = self._serial.readline()
        if not raw:
            return ""
        if isinstance(raw, bytes):
            return raw.decode(self._encoding, errors=self._errors)
        return raw

    def close(self) -> None:
        self._closed = True
        if self._serial is not None:
            self._serial.close()
            self._serial = None


class SimulatedSource(ReadingSource):
    """Streams synthetic ESP32-contract lines in real time (dashboard demo).

    One line is emitted roughly every ``1 / sampling_rate_hz`` seconds, so
    the dashboard behaves as if a device were connected.  ``mode`` chooses
    the simulated activity so the live activity tracker (steps / stillness)
    has a plausible signal to measure:

        - ``"mixed"``   : alternates sitting and walking phases,
        - ``"walking"`` : a continuous walking gait,
        - ``"sitting"`` : a near-stationary baseline,
        - ``"typing"``  : seated with brief hand/wrist bursts (typing).

    Values come from the shared :class:`~app.sensors.simulator.SensorSimulator`
    scenarios, so this feed is consistent with the rest of the simulator
    (provisional, software-test data - docs/DATA_CONTRACT.md).
    """

    def __init__(
        self,
        mode: str = "mixed",
        *,
        sampling_rate_hz: int = 25,
        seed: Optional[int] = 7,
        sitting_seconds: float = 60.0,
        walking_seconds: float = 30.0,
    ) -> None:
        if mode not in ("mixed", "walking", "sitting", "typing"):
            raise ValueError(f"Unknown simulator mode: {mode!r}")
        from app.sensors.simulated import raw_reading_to_line, to_raw_readings
        from app.sensors.simulator import SensorSimulator

        self._raw_reading_to_line = raw_reading_to_line
        self._to_raw_readings = to_raw_readings

        self.mode = mode
        self.sampling_rate_hz = int(max(sampling_rate_hz, 1))
        self.seed = seed
        self.sitting_seconds = float(sitting_seconds)
        self.walking_seconds = float(walking_seconds)
        self._closed = False
        self._index = 0
        self._zero = time.monotonic()
        self._sims = {
            "baseline": SensorSimulator(
                "baseline", seed=seed, sampling_rate_hz=self.sampling_rate_hz
            ),
            "walking": SensorSimulator(
                "walking", seed=seed, sampling_rate_hz=self.sampling_rate_hz
            ),
            "typing": SensorSimulator(
                "typing", seed=seed, sampling_rate_hz=self.sampling_rate_hz
            ),
        }

    def _scenario_for(self, elapsed: float) -> str:
        if self.mode == "walking":
            return "walking"
        if self.mode == "sitting":
            return "baseline"
        if self.mode == "typing":
            return "typing"
        cycle = self.sitting_seconds + self.walking_seconds
        phase = elapsed % cycle if cycle > 0 else 0.0
        return "walking" if phase >= self.sitting_seconds else "baseline"

    def readline(self) -> Optional[str]:
        if self._closed:
            return None
        time.sleep(1.0 / self.sampling_rate_hz)
        if self._closed:
            return None
        elapsed = time.monotonic() - self._zero
        scenario = self._scenario_for(elapsed)
        sample = self._sims[scenario].generate_one(
            datetime.now(timezone.utc), index=self._index
        )
        raw = self._to_raw_readings(
            [sample],
            session_id="live-sim",
            start_time_ms=int(round(self._index * 1000.0 / self.sampling_rate_hz)),
            device="Simulator",
        )[0]
        self._index += 1
        return self._raw_reading_to_line(raw) + "\n"

    def close(self) -> None:
        self._closed = True


def open_source(kind: str, **kwargs) -> ReadingSource:
    """Build a ReadingSource from a transport name and options."""
    kind = (kind or "").lower()
    if kind == "file":
        return FileSource(kwargs["path"])
    if kind == "iterable":
        return IterableSource(kwargs["lines"])
    if kind == "serial":
        return SerialSource(
            kwargs["port"],
            baud_rate=kwargs.get("baud_rate", 115200),
            timeout=kwargs.get("timeout", 1.0),
            serial_factory=kwargs.get("serial_factory"),
        )
    if kind == "simulated":
        return SimulatedSource(
            kwargs.get("mode", "mixed"),
            sampling_rate_hz=kwargs.get("sampling_rate_hz", 25),
            seed=kwargs.get("seed", 7),
        )
    raise ValueError(f"Unknown source kind: {kind!r}")
