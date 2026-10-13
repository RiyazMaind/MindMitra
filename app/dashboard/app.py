"""MindMitra dashboard (Streamlit entry point).

Two tabs:

    - **Guided session** (default): the student says how they feel, starts a
      session, and is walked through the recommended activity with a timed,
      on-screen guide (breathing phases animate and count down; other
      activities step through their instructions), then logs brief feedback.
      See :mod:`app.dashboard.guided_ui`.
    - **Live sensor readings**: exactly what the ESP32-S3 is sending over USB
      serial, as it arrives - one row per parsed sample in the 11-field
      contract order.  No inputs, questions, buttons, or analysis on screen,
      and no simulation - missing or non-finite values are shown as blanks,
      never as zeros.

Reading and rendering are decoupled: a background thread owns the serial
port and appends parsed rows to a shared buffer, while a Streamlit fragment
re-renders that buffer on a timer.  This keeps the port open continuously
and lets the page repaint reliably (a long-running read loop inside the
script itself can leave the UI frozen on its first frame).  The reader also
reconnects when the USB device re-enumerates or the stream goes quiet, so
monitoring resumes on its own instead of hanging on a stale handle.  Newest
rows are shown first, with a live rate/age readout.

Run from the repository root::

    streamlit run app/dashboard/app.py
    # or
    python -m app.dashboard

The port and baud rate come from ``app.config.ESP32`` and can be overridden
without a UI via the ``MINDMITRA_PORT`` / ``MINDMITRA_BAUD`` environment
variables.  MindMitra is a wellbeing-support prototype, not a medical
device (docs/SAFETY_PRIVACY.md).
"""

from __future__ import annotations

import os
import sys
import threading
import time
from collections import deque
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import streamlit as st

from app.config import ESP32, PROJECT_NAME, VERSION
from app.dashboard.guided_ui import render_guided_session
from app.sensors.contract import FIELDS
from app.sensors.parser import ParseStatus, describe_line, parse_line
from app.sensors.sources import SerialSource

_MAX_ROWS = 200
_REFRESH_SECONDS = 0.5
_RECONNECT_SECONDS = 3.0
_STALE_SECONDS = 10.0
_RATE_WINDOW_SECONDS = 5.0

_PORT = os.environ.get("MINDMITRA_PORT", ESP32["port"])
_BAUD = int(os.environ.get("MINDMITRA_BAUD", ESP32["baud_rate"]))


def _row(reading) -> dict:
    """One row in contract field order; None becomes a blank, never a zero."""
    return {
        name: ("" if getattr(reading, name) is None else getattr(reading, name))
        for name in FIELDS
    }


def _markdown_table(rows) -> str:
    """Render rows as a plain Markdown table.

    Deliberately avoids ``st.dataframe``/``st.table``: those import pandas,
    which imports numpy, and some locked-down environments block numpy's
    compiled ``mtrand`` module via Application Control policy.  A text table
    needs neither library.
    """
    if not rows:
        return "_No rows yet._"
    header = "| " + " | ".join(FIELDS) + " |"
    separator = "| " + " | ".join(["---"] * len(FIELDS)) + " |"
    body = [
        "| " + " | ".join(str(row[name]) for name in FIELDS) + " |"
        for row in rows
    ]
    return "\n".join([header, separator, *body])


class _LiveReader:
    """Owns the serial port on a background thread and buffers parsed rows."""

    def __init__(self, port: str, baud_rate: int) -> None:
        self.port = port
        self.baud_rate = baud_rate
        self._lock = threading.Lock()
        self._rows: deque = deque(maxlen=_MAX_ROWS)
        self._counts = {"rows": 0, "skipped": 0, "malformed": 0, "wrong": 0}
        self._status = f"Connecting to {port} at {baud_rate} baud..."
        self._error: str | None = None
        self._heartbeat = 0
        self._timeouts = 0
        self._last_line_at: float | None = None
        self._opened_at: float | None = None
        self._recent: deque = deque(maxlen=4096)
        self._rejected: deque = deque(maxlen=20)
        self._reconnects = 0
        self._thread = threading.Thread(target=self._run, name="mindmitra-live", daemon=True)
        self._stop = threading.Event()

    def start(self) -> "_LiveReader":
        if not self._thread.is_alive():
            self._thread.start()
        return self

    def snapshot(self):
        now = time.monotonic()
        with self._lock:
            cutoff = now - _RATE_WINDOW_SECONDS
            recent = sum(1 for t in self._recent if t >= cutoff)
            return {
                "rows": list(self._rows)[::-1],  # newest first
                "counts": dict(self._counts),
                "status": self._status,
                "error": self._error,
                "heartbeat": self._heartbeat,
                "timeouts": self._timeouts,
                "reconnects": self._reconnects,
                "rejected": list(self._rejected),
                "rate": recent / _RATE_WINDOW_SECONDS,
                "last_line_ago": (
                    None if self._last_line_at is None else now - self._last_line_at
                ),
                "opened_ago": (
                    None if self._opened_at is None else now - self._opened_at
                ),
            }

    def close(self) -> None:
        self._stop.set()

    def _set(self, *, status: str | None = None, error: str | None = None) -> None:
        with self._lock:
            if status is not None:
                self._status = status
            self._error = error

    def _record(self, outcome) -> None:
        now = time.monotonic()
        with self._lock:
            self._heartbeat += 1
            if outcome.status == ParseStatus.OK:
                self._rows.append(_row(outcome.reading))
                self._recent.append(now)
                self._counts["rows"] += 1
            elif outcome.status == ParseStatus.WRONG_FIELD_COUNT:
                self._counts["wrong"] += 1
                self._rejected.append(describe_line(outcome.raw_line))
            elif outcome.status == ParseStatus.MALFORMED:
                self._counts["malformed"] += 1
                self._rejected.append(describe_line(outcome.raw_line))
            elif outcome.status == ParseStatus.SKIPPED:
                self._counts["skipped"] += 1

    def _run(self) -> None:
        while not self._stop.is_set():
            source = None
            try:
                self._set(
                    status=(
                        f"Connected to {self.port} at {self.baud_rate} baud. "
                        "Waiting for data..."
                    ),
                    error=None,
                )
                with self._lock:
                    self._opened_at = time.monotonic()
                    self._last_line_at = None
                source = SerialSource(self.port, baud_rate=self.baud_rate, timeout=1.0)
                while not self._stop.is_set():
                    line = source.readline()
                    if line is None:
                        break
                    if line == "":
                        # Read timed out: still connected, no complete line yet.
                        with self._lock:
                            self._timeouts += 1
                            self._heartbeat += 1
                            reference = self._last_line_at or self._opened_at
                        if reference is not None and time.monotonic() - reference > _STALE_SECONDS:
                            self._set(status="No data; reconnecting to the port...")
                            break
                        continue
                    with self._lock:
                        self._last_line_at = time.monotonic()
                    outcome = parse_line(line, session_id="live", device="ESP32-S3")
                    self._record(outcome)
                    if outcome.status in (ParseStatus.OK, ParseStatus.HEADER):
                        self._set(
                            status=(
                                f"Live from {self.port} at {self.baud_rate} baud."
                            ),
                            error=None,
                        )
            except Exception as exc:
                self._set(
                    status=f"Serial error; retrying in {_RECONNECT_SECONDS:.0f}s",
                    error=f"{type(exc).__name__}: {exc}",
                )
            finally:
                if source is not None:
                    try:
                        source.close()
                    except Exception:
                        pass
            if not self._stop.is_set():
                with self._lock:
                    self._reconnects += 1
                time.sleep(_RECONNECT_SECONDS)


@st.cache_resource(show_spinner=False)
def _reader(port: str, baud_rate: int) -> _LiveReader:
    """One shared reader per (port, baud) for the life of the server process."""
    return _LiveReader(port, baud_rate).start()


@st.fragment(run_every=_REFRESH_SECONDS)
def _render(reader: _LiveReader) -> None:
    snap = reader.snapshot()
    age = "never" if snap["last_line_ago"] is None else f"{snap['last_line_ago']:.1f}s ago"
    if snap["error"]:
        st.error(f"{snap['status']} -- {snap['error']}")
    else:
        st.success(f"{snap['status']} | last data line: {age}")

    counts = snap["counts"]
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Rows", f"{counts['rows']}")
    c2.metric("Rate (last 5s)", f"{snap['rate']:.1f}/s")
    c3.metric("Last line", age)
    c4.metric("Reconnects", f"{snap['reconnects']}")
    st.caption(
        f"skipped: {counts['skipped']} | malformed: {counts['malformed']} | "
        f"wrong fields: {counts['wrong']} | reads: {snap['heartbeat']} | "
        f"timeouts: {snap['timeouts']}"
    )

    # Temporary diagnostic: show the raw bytes of rejected lines with the
    # number of fields the parser detected, so a mis-formatted stream (or a
    # baud/port mismatch) can be identified from the exact input.
    if snap["rejected"]:
        with st.expander(
            f"Rejected lines (diagnostic, last {len(snap['rejected'])})"
        ):
            st.code("\n".join(snap["rejected"]), language="text")

    st.markdown(_markdown_table(snap["rows"]))


def main() -> None:
    st.set_page_config(page_title=f"{PROJECT_NAME} v{VERSION}", layout="wide")
    st.title(f"{PROJECT_NAME} v{VERSION}")
    st.caption(
        "A wellbeing-support prototype, not a medical device. You say how you "
        "feel; MindMitra suggests and guides an activity, then records your own "
        "report alongside (never instead of) the sensor readings."
    )

    guided_tab, live_tab = st.tabs(["Guided session", "Live sensor readings"])
    with guided_tab:
        render_guided_session()
    with live_tab:
        st.subheader("Live sensor readings")
        st.caption(
            "Exactly what the device sends, as it arrives (newest first). A "
            "blank cell is a missing/non-finite value (stored as null, never "
            "zero). Units are uncalibrated; this prototype does not detect or "
            "classify stress."
        )
        _render(_reader(_PORT, _BAUD))


if __name__ == "__main__":
    main()
