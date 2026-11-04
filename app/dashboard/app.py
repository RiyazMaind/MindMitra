"""MindMitra dashboard (Streamlit entry point).

Two tabs:

    - **Guided session** (default): the student says how they feel, starts a
      session, and is walked through the recommended activity with a timed,
      on-screen guide (breathing phases animate and count down; other
      activities step through their instructions), then logs brief feedback.
      See :mod:`app.dashboard.guided_ui`.
    - **Live sensor readings**: exactly what the ESP32-S3 is sending over USB
      serial, as it arrives - one row per parsed sample in the 11-field
      contract order.  No questions, buttons, or analysis on screen - missing
      or non-finite values are shown as blanks, never as zeros.
    - **Activity banner** (top of the page): rolling-window movement
      state, the study-session timer with a once-per-interval break
      reminder, sensor-data freshness, and steps, all measured from the
      MPU6050 stream while a live stream flows.  The session timer
      accumulates across brief hand movements and resets only after
      sustained activity is confirmed; a wrist sensor cannot confirm
      sitting posture, so the timer is a study session, not proof of
      sitting.  See :mod:`app.dashboard.activity_tracker`,
      :mod:`app.processing.movement`, and docs/MOVEMENT_SESSION.md.

The sidebar picks the live data source: a built-in simulator (demo scenes,
including walking and typing, so movement classification and steps can be
exercised without hardware) or the real serial port.  Steps, movement
states, and session timing are approximate engineering defaults, not a
medical or sport tracker.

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
# Streamlit puts this script's folder (app/dashboard) at the front of
# sys.path, and this file is named app.py, so `import app` would load
# the script instead of the package. Keep the repo root in front, and
# drop a non-package module named app if a previous import cached it.
_root = str(_ROOT)
if _root in sys.path:
    sys.path.remove(_root)
sys.path.insert(0, _root)
_cached_app = sys.modules.get("app")
if _cached_app is not None and not hasattr(_cached_app, "__path__"):
    del sys.modules["app"]

import streamlit as st

from app.config import ESP32, MOVEMENT, PROJECT_NAME, SENSOR_SOURCE, VERSION
from app.dashboard.activity_tracker import ActivityTracker, format_duration
from app.dashboard.guided_capture import guided_device_window
from app.dashboard.guided_ui import render_guided_session
from app.processing.movement import DataStatus, MovementState
from app.sensors.contract import FIELDS
from app.sensors.parser import ParseStatus, describe_line, parse_line
from app.sensors.sources import SerialSource, SimulatedSource

_MAX_ROWS = 200
_REFRESH_SECONDS = 0.5
_RECONNECT_SECONDS = 3.0
_STALE_SECONDS = 10.0
_RATE_WINDOW_SECONDS = 5.0
_SIM_RATE = 25
_SIM_SEED = 7
_DEMO_MODES = {
    "Mixed (sitting & walking)": "mixed",
    "Sitting still (baseline)": "sitting",
    "Walking around": "walking",
    "Typing at a desk": "typing",
}

_PORT = os.environ.get("MINDMITRA_PORT", ESP32["port"])
_BAUD = int(os.environ.get("MINDMITRA_BAUD", ESP32["baud_rate"]))


def _break_reminder_seconds() -> float:
    """45 min by default; ``MINDMITRA_SEDENTARY_MINUTES`` overrides for demos."""
    minutes = os.environ.get("MINDMITRA_SEDENTARY_MINUTES")
    if minutes:
        try:
            return max(60.0, float(minutes) * 60.0)
        except ValueError:
            pass
    return float(MOVEMENT.get("break_reminder_seconds", 2700.0))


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

    def __init__(
        self,
        port: str,
        baud_rate: int,
        *,
        source_kind: str = "serial",
        sim_mode: str = "mixed",
        sim_rate: int = _SIM_RATE,
        sim_seed: int = _SIM_SEED,
    ) -> None:
        self.port = port
        self.baud_rate = baud_rate
        self.source_kind = source_kind
        self.sim_mode = sim_mode
        self.sim_rate = sim_rate
        self.sim_seed = sim_seed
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
        self.tracker = ActivityTracker(
            config={"break_reminder_seconds": _break_reminder_seconds()}
        )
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
                "activity": self.tracker.summary(now),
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
                self.tracker.feed(outcome.reading, now=now)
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
                if self.source_kind == "simulated":
                    placeholder = f"simulator ('{self.sim_mode}' mode)"
                    self._set(status=f"Connected to the {placeholder}...", error=None)
                    with self._lock:
                        self._opened_at = time.monotonic()
                        self._last_line_at = None
                        self.tracker.reset()
                    source = SimulatedSource(
                        self.sim_mode,
                        sampling_rate_hz=self.sim_rate,
                        seed=self.sim_seed,
                    )
                else:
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
                        if self.source_kind == "simulated":
                            self._set(
                                status=f"Live from the {placeholder}.", error=None
                            )
                        else:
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


class _LiveReaderPool:
    """Owns the single live reader and swaps sources without leaking threads.

    The top-level script re-executes on every Streamlit rerun, so a module
    global would rebuild (and leak) a reader each time.  This pool therefore
    lives inside a ``st.cache_resource`` slot (like the original reader) and
    keeps at most one child thread: switching the live data source closes the
    current reader before starting its replacement, so the serial port never
    stays locked and no read thread piles up per interaction.
    """

    def __init__(self, port: str, baud_rate: int) -> None:
        self.port = port
        self.baud_rate = baud_rate
        self._lock = threading.RLock()
        self._reader: _LiveReader | None = None
        self._key: tuple | None = None
        self._paused = False

    def pause(self) -> None:
        """Close the live reader and keep the port free until :meth:`resume`."""
        with self._lock:
            self._paused = True
            current = self._reader
        if current is not None:
            current.close()
            current._thread.join(timeout=3.0)

    def resume(self) -> None:
        """Allow :meth:`get` to open the port again on its next call."""
        with self._lock:
            self._paused = False

    def get(self, key: tuple, make) -> _LiveReader:
        """Return the reader matching ``key``, replacing/restarting as needed.

        While paused, this returns the existing reader without starting a
        thread, so a guided capture can hold the serial port.
        """
        with self._lock:
            current = self._reader
            if self._paused:
                if current is not None and self._key == key:
                    return current
                if current is not None:
                    current.close()
                    current._thread.join(timeout=3.0)
                reader = make()
                self._reader = reader
                self._key = key
                return reader
            if (
                current is not None
                and self._key == key
                and current._thread.is_alive()
            ):
                return current
            if current is not None:
                current.close()
                current._thread.join(timeout=2.0)
            reader = make()
            self._reader = reader
            self._key = key
            reader.start()
            return reader


@st.cache_resource(show_spinner=False)
def _pool(port: str, baud_rate: int) -> _LiveReaderPool:
    """One reader pool per (port, baud) for the life of the server process."""
    return _LiveReaderPool(port, baud_rate)


def _choose_source() -> str:
    """Sidebar controls for the live data source (simulator or real serial)."""
    st.sidebar.header("Live data")
    using_serial = SENSOR_SOURCE == "esp32"
    labels = ["Simulator (demo)", "Serial (ESP32)"]
    choice = st.sidebar.radio(
        "Source",
        labels,
        index=1 if using_serial else 0,
        help=(
            "Simulator streams a synthetic device feed so the dashboard works "
            "without hardware. Serial reads the real ESP32-S3."
        ),
    )
    if choice == "Serial (ESP32)":
        st.sidebar.caption(f"{_PORT} at {_BAUD} baud.")
        return "serial"
    mode_label = st.sidebar.radio("Simulator scene", list(_DEMO_MODES), index=0)
    return "simulated:" + _DEMO_MODES[mode_label]


def _reader_for(choice: str) -> _LiveReader:
    if choice.startswith("simulated:"):
        mode = choice.split(":", 1)[1]
        key = ("simulated", mode, _SIM_RATE, _SIM_SEED)
        return _pool(_PORT, _BAUD).get(
            key,
            lambda: _LiveReader(
                _PORT,
                _BAUD,
                source_kind="simulated",
                sim_mode=mode,
                sim_rate=_SIM_RATE,
                sim_seed=_SIM_SEED,
            ),
        )
    key = ("serial", _PORT, _BAUD)
    return _pool(_PORT, _BAUD).get(
        key,
        lambda: _LiveReader(_PORT, _BAUD, source_kind="serial"),
    )


@st.fragment(run_every=_REFRESH_SECONDS)
def _render_activity_banner(reader: _LiveReader) -> None:
    """Movement state + study session + sensor status, with a walk nudge.

    A fragment (like the live table) so it keeps ticking while the page sits
    idle - a reminder to stand up must appear without any interaction.  The
    reminder fires once per sitting interval (docs/MOVEMENT_SESSION.md).
    """
    warn_seconds = _break_reminder_seconds()
    snap = reader.snapshot()
    activity = snap["activity"]
    age = snap["last_line_ago"]

    if age is None or (snap["error"] and age is None):
        st.caption(
            "Activity (movement state / study session) appears once live "
            "sensor data starts arriving..."
        )
        return

    state_labels = {
        MovementState.LOW_MOVEMENT: "Low (still)",
        MovementState.BRIEF_MOVEMENT: "Brief movement",
        MovementState.SUSTAINED_ACTIVITY: "Sustained activity",
        MovementState.UNKNOWN: "Assessing\u2026",
    }
    status_labels = {
        DataStatus.OK: "Live",
        DataStatus.STALE: "Stale",
        DataStatus.MISSING: "No data",
    }

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Steps", f"{activity.steps}")
    c2.metric("Movement", state_labels[activity.movement_state])
    c3.metric("Study session", format_duration(activity.sedentary_seconds))
    c4.metric("Sensor", status_labels[activity.data_status])

    if activity.data_status is not DataStatus.OK:
        st.info(
            "Sensor data is not arriving - the study-session timer is "
            "paused. Missing data is treated as unknown, never as proof "
            "of sitting or of movement."
        )
    else:
        window = activity.window
        coverage = "" if window is None else (
            f" Last window: {window.coverage * 100:.0f}% coverage, "
            f"active fraction {window.active_fraction * 100:.0f}%."
        )
        st.caption(
            "Movement comes from the wrist IMU (motion only - it cannot "
            "confirm sitting posture, so the timer is a study session, "
            "not proof of sitting; docs/MOVEMENT_SESSION.md)." + coverage
        )

    session = activity.sedentary_seconds
    if activity.reminder_fired:
        st.warning(
            f"Break reminder: you have been studying for "
            f"{format_duration(session)} without a confirmed activity "
            "break. Stand up and move around for a minute - the session "
            "timer restarts once sustained activity is detected. "
            "(Reminder shown once per session interval.)"
        )
    elif session is not None and activity.data_status is DataStatus.OK:
        if session >= warn_seconds:
            st.warning(
                f"Study session at {format_duration(session)} - please "
                "take a short walk around; a minute is enough."
            )
        elif session >= warn_seconds * 0.8:
            st.info(
                f"Study session at {format_duration(session)} - a brief "
                "walk break is coming up in a little bit."
            )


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

    source_choice = _choose_source()
    reader = _reader_for(source_choice)

    st.subheader("Activity")
    _render_activity_banner(reader)

    guided_tab, live_tab = st.tabs(["Guided session", "Live sensor readings"])
    def _open_guided_window():
        return guided_device_window(
            source_choice,
            port=_PORT,
            baud_rate=_BAUD,
            gate=_pool(_PORT, _BAUD),
        )

    with guided_tab:
        render_guided_session(
            _open_guided_window,
            uses_device=source_choice == "serial",
        )
    with live_tab:
        st.subheader("Live sensor readings")
        st.caption(
            "Exactly what the device sends, as it arrives (newest first). A "
            "blank cell is a missing/non-finite value (stored as null, never "
            "zero). Units are uncalibrated; this prototype does not detect or "
            "classify stress. "
            "Source: "
            + (
                f"simulator demo, '{source_choice.split(':', 1)[1]}' scene"
                if source_choice.startswith("simulated:")
                else f"serial port {_PORT} at {_BAUD} baud"
            )
            + "."
        )
        _render(reader)


if __name__ == "__main__":
    main()
