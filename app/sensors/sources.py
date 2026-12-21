"""
MindMitra - Reading Sources (transport layer)
==============================================
Isolates where sensor lines come from so the ingestion pipeline does not
care whether data arrives over USB serial, a recorded file, or an
in-memory iterable.

The ESP32 streams the same CSV over USB serial (PySerial) or Bluetooth
Low Energy.  Keeping the transport behind this interface lets either
link feed the parser, storage, or collector.
"""

from __future__ import annotations

import queue
import threading
import time
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Iterable, Iterator, List, Optional


class ReadingSource(ABC):
    """
    A source of raw text lines.

    Implementations return the next line, an empty string when a read
    timed out, or ``None`` when the source is exhausted or closed.
    """

    @abstractmethod
    def readline(self) -> Optional[str]:
        """Return the next line, ``""`` on timeout, or ``None`` when done."""

    def write_line(self, text: str) -> None:
        """Send one command line to the wearable. Default is a no-op."""
        return None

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

    def write_line(self, text: str) -> None:
        if self._closed:
            return
        self._ensure_open()
        payload = text if str(text).endswith("\n") else f"{text}\n"
        data = payload.encode(self._encoding, errors=self._errors)
        self._serial.write(data)
        flush = getattr(self._serial, "flush", None)
        if callable(flush):
            flush()

    def close(self) -> None:
        self._closed = True
        if self._serial is not None:
            self._serial.close()
            self._serial = None


# Nordic UART Service. The firmware notifies CSV lines on the TX UUID.
BLE_DEVICE_NAME = "MindMitra"
BLE_SERVICE_UUID = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"
BLE_RX_UUID = "6e400002-b5a3-f393-e0a9-e50e24dcca9e"
BLE_TX_UUID = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"


class LineAssembler:
    """Rebuild newline-terminated lines from BLE notification chunks."""

    def __init__(self) -> None:
        self._buf = ""

    def feed(self, chunk) -> List[str]:
        if chunk is None:
            return []
        if isinstance(chunk, bytes):
            text = chunk.decode("utf-8", errors="replace")
        else:
            text = str(chunk)
        self._buf += text
        lines: List[str] = []
        while True:
            index = self._buf.find("\n")
            if index < 0:
                break
            lines.append(self._buf[: index + 1])
            self._buf = self._buf[index + 1 :]
        return lines


class _BleakChunkReader:
    """Background BLE client that queues notification payloads."""

    def __init__(
        self,
        *,
        device_name: str = BLE_DEVICE_NAME,
        address: Optional[str] = None,
        scan_seconds: float = 8.0,
    ) -> None:
        self.device_name = device_name
        self.address = address
        self.scan_seconds = scan_seconds
        self._queue: queue.Queue = queue.Queue()
        self._outbox: queue.Queue = queue.Queue()
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._error: Optional[BaseException] = None
        self._thread = threading.Thread(
            target=self._run, name="mindmitra-ble", daemon=True
        )

    def start(self) -> None:
        self._thread.start()
        if not self._ready.wait(timeout=self.scan_seconds + 8.0):
            self.close()
            raise TimeoutError(
                f"Bluetooth device {self.device_name!r} was not found. "
                "Power the wearable, keep it near the laptop, and try again."
            )
        if self._error is not None:
            raise self._error

    def read(self, timeout: float):
        if self._error is not None and self._queue.empty():
            raise self._error
        try:
            return self._queue.get(timeout=max(timeout, 0.0))
        except queue.Empty:
            if self._error is not None:
                raise self._error
            return b""

    def write(self, data) -> int:
        if isinstance(data, str):
            payload = data.encode("utf-8")
        else:
            payload = bytes(data)
        self._outbox.put(payload)
        return len(payload)

    def close(self) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=3.0)

    def _run(self) -> None:
        try:
            import asyncio

            asyncio.run(self._async_main())
        except Exception as exc:  # surfaced to the reader thread
            self._error = exc
            self._ready.set()

    async def _async_main(self) -> None:
        import asyncio

        try:
            from bleak import BleakClient, BleakScanner
        except ImportError as exc:
            raise RuntimeError(
                "Wireless capture needs the bleak package. "
                "Install it with: pip install bleak"
            ) from exc

        device = None
        if self.address:
            device = await BleakScanner.find_device_by_address(
                self.address, timeout=self.scan_seconds
            )
        if device is None:
            device = await BleakScanner.find_device_by_filter(
                lambda found, adv: self._matches(found, adv),
                timeout=self.scan_seconds,
            )
        if device is None:
            raise TimeoutError(
                f"Bluetooth device {self.device_name!r} was not found. "
                "Power the wearable, keep it near the laptop, and try again."
            )

        def _on_notify(_handle, data: bytearray) -> None:
            self._queue.put(bytes(data))

        async with BleakClient(device) as client:
            await client.start_notify(BLE_TX_UUID, _on_notify)
            self._ready.set()
            while not self._stop.is_set() and client.is_connected:
                try:
                    payload = self._outbox.get_nowait()
                except queue.Empty:
                    payload = None
                if payload:
                    try:
                        await client.write_gatt_char(
                            BLE_RX_UUID, payload, response=False
                        )
                    except Exception:
                        pass
                await asyncio.sleep(0.05)
            try:
                await client.stop_notify(BLE_TX_UUID)
            except Exception:
                pass
        if not self._stop.is_set():
            raise ConnectionError("Bluetooth connection to MindMitra closed")

    def _matches(self, found, adv) -> bool:
        names = {
            (found.name or "").strip(),
            (getattr(adv, "local_name", None) or "").strip(),
        }
        if self.device_name in names:
            return True
        uuids = [str(item).lower() for item in (getattr(adv, "service_uuids", None) or [])]
        return BLE_SERVICE_UUID in uuids


class BleSource(ReadingSource):
    """Reads the ESP32 CSV stream over Bluetooth Low Energy.

    ``chunk_reader`` can be injected for tests. The live path scans for
    the wearable named ``MindMitra`` and reassembles notify chunks into
    the same newline-terminated lines USB serial already produces.
    """

    def __init__(
        self,
        *,
        device_name: str = BLE_DEVICE_NAME,
        address: Optional[str] = None,
        timeout: float = 1.0,
        chunk_reader=None,
    ) -> None:
        self.device_name = device_name
        self.address = address
        self.timeout = timeout
        self._chunk_reader = chunk_reader
        self._assembler = LineAssembler()
        self._pending: List[str] = []
        self._closed = False
        self._opened = chunk_reader is not None

    def _ensure_open(self) -> None:
        if self._opened:
            return
        reader = _BleakChunkReader(
            device_name=self.device_name, address=self.address
        )
        reader.start()
        self._chunk_reader = reader
        self._opened = True

    def readline(self) -> Optional[str]:
        if self._closed:
            return None
        self._ensure_open()
        deadline = time.monotonic() + self.timeout
        while True:
            if self._pending:
                return self._pending.pop(0)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return ""
            chunk = self._chunk_reader.read(remaining)
            if chunk is None:
                return None
            if chunk == b"" or chunk == "":
                continue
            self._pending.extend(self._assembler.feed(chunk))

    def write_line(self, text: str) -> None:
        if self._closed:
            return
        self._ensure_open()
        writer = getattr(self._chunk_reader, "write", None)
        if not callable(writer):
            return
        payload = text if str(text).endswith("\n") else f"{text}\n"
        writer(payload.encode("utf-8"))

    def close(self) -> None:
        self._closed = True
        if self._chunk_reader is not None:
            try:
                self._chunk_reader.close()
            except Exception:
                pass
            self._chunk_reader = None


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
    if kind == "ble":
        return BleSource(
            device_name=kwargs.get("device_name", BLE_DEVICE_NAME),
            address=kwargs.get("address"),
            timeout=kwargs.get("timeout", 1.0),
            chunk_reader=kwargs.get("chunk_reader"),
        )
    if kind == "simulated":
        return SimulatedSource(
            kwargs.get("mode", "mixed"),
            sampling_rate_hz=kwargs.get("sampling_rate_hz", 25),
            seed=kwargs.get("seed", 7),
        )
    raise ValueError(f"Unknown source kind: {kind!r}")
