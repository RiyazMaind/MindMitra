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

from abc import ABC, abstractmethod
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
    raise ValueError(f"Unknown source kind: {kind!r}")
