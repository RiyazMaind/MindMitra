"""MindMitra dashboard (Streamlit entry point).

The top of the page is three cards. Heart rate and skin response each
have a button: click Heart rate and wait 20 seconds, or click Skin
response and wait 10 seconds, then the card shows that window's average.
During an activity those two cards keep updating from the device. After
the session, a graph shows how the readings changed. The third card
shows steps walked and how long the student has been sitting at the
same place. There is no raw sample table. Below the cards, the guided
session walks the student through a recommended activity. See
:mod:`app.dashboard.readouts` and :mod:`app.dashboard.guided_ui`.

The sidebar picks the live data source: a built-in simulator (demo scenes,
including walking and typing, so movement classification and steps can be
exercised without hardware), Bluetooth to the battery wearable, or the
USB serial port.  Steps, movement states, and session timing are
approximate engineering defaults, not a medical or sport tracker.

Reading and rendering are decoupled: a background thread owns the serial
port and appends parsed rows to a shared buffer, while a Streamlit fragment
re-renders that buffer on a timer.  This keeps the port open continuously
and lets the page repaint reliably (a long-running read loop inside the
script itself can leave the UI frozen on its first frame).  The reader also
reconnects when the USB device re-enumerates or the stream goes quiet, so
monitoring resumes on its own instead of hanging on a stale handle.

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

import html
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

from app.config import ACTIVITIES, ESP32, MOVEMENT, PROJECT_NAME, SENSOR_SOURCE
from app.dashboard.activity_tracker import ActivityTracker
from app.dashboard.guided_capture import guided_device_window
from app.dashboard.guided_ui import (
    activity_counts,
    current_user,
    jump_to_activity,
    render_guided_session,
)
from app.dashboard.readouts import (
    TenSecondTrends,
    finish_click_measure,
    gsr_band,
    gsr_suggested_activity,
    heart_contact_state,
    heart_rate_band,
    heart_rate_suggested_activity,
    held_display_bpm,
    held_heart_measure,
    held_skin_measure,
    live_rolling_average,
    skin_contact_state,
    _HEART_SECONDS,
    _SKIN_SECONDS,
    live_sitting_seconds,
    live_step_count,
    render_trend_graphs,
)
from app.dashboard.status import (
    BREAK_REMINDER_TEXT,
    break_reminder_text,
    connection_status,
    friendly_link_error,
    render_connection_status,
)
from app.dashboard.theme import PAGE_CSS
from app.processing.movement import DataStatus
from app.sensors.parser import ParseStatus, parse_line
from app.sensors.sources import BLE_DEVICE_NAME, BleSource, SerialSource, SimulatedSource

_TRACE_SAMPLES = 4000  # a little over two minutes at 25 Hz
_REFRESH_SECONDS = 0.5
_ACTIVITY_NAMES = {item["id"]: item["name"] for item in ACTIVITIES}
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
    """2 min for testing; ``MINDMITRA_SEDENTARY_MINUTES`` overrides."""
    minutes = os.environ.get("MINDMITRA_SEDENTARY_MINUTES")
    if minutes:
        try:
            return max(60.0, float(minutes) * 60.0)
        except ValueError:
            pass
    return float(MOVEMENT.get("break_reminder_seconds", 120.0))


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
        self._trace: deque = deque(maxlen=_TRACE_SAMPLES)
        self._counts = {"rows": 0, "skipped": 0, "malformed": 0, "wrong": 0}
        if source_kind == "ble":
            self._status = f"Connecting to {BLE_DEVICE_NAME} over Bluetooth..."
        else:
            self._status = f"Connecting to {port} at {baud_rate} baud..."
        self._error: str | None = None
        self._heartbeat = 0
        self._timeouts = 0
        self._last_line_at: float | None = None
        self._opened_at: float | None = None
        self._recent: deque = deque(maxlen=4096)
        self._reconnects = 0
        self._source = None
        self._vibrated_interval = None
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
                "trace": list(self._trace),
                "counts": dict(self._counts),
                "status": self._status,
                "error": self._error,
                "heartbeat": self._heartbeat,
                "timeouts": self._timeouts,
                "reconnects": self._reconnects,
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
                reading = outcome.reading
                steps_before = self.tracker.steps
                self.tracker.feed(reading, now=now)
                step = self.tracker.steps - steps_before
                self._trace.append({
                    "t": now,
                    "bpm": reading.bpm,
                    "gsr": reading.gsr_adc,
                    "ir": reading.ir,
                    "step": step if step > 0 else 0,
                    "time_ms": reading.time_ms,
                })
                self._recent.append(now)
                self._counts["rows"] += 1
            elif outcome.status == ParseStatus.WRONG_FIELD_COUNT:
                self._counts["wrong"] += 1
            elif outcome.status == ParseStatus.MALFORMED:
                self._counts["malformed"] += 1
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
                elif self.source_kind == "ble":
                    self._set(
                        status=(
                            f"Connected to {BLE_DEVICE_NAME} over Bluetooth. "
                            "Waiting for data..."
                        ),
                        error=None,
                    )
                    with self._lock:
                        self._opened_at = time.monotonic()
                        self._last_line_at = None
                    source = BleSource(timeout=1.0)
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
                with self._lock:
                    self._source = source
                    self._vibrated_interval = None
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
                            stale = (
                                "No data; reconnecting over Bluetooth..."
                                if self.source_kind == "ble"
                                else "No data; reconnecting to the port..."
                            )
                            self._set(status=stale)
                            break
                        continue
                    with self._lock:
                        self._last_line_at = time.monotonic()
                    outcome = parse_line(line, session_id="live", device="ESP32-S3")
                    self._record(outcome)
                    self._maybe_vibrate()
                    if outcome.status in (ParseStatus.OK, ParseStatus.HEADER):
                        if self.source_kind == "simulated":
                            self._set(
                                status=f"Live from the {placeholder}.", error=None
                            )
                        elif self.source_kind == "ble":
                            self._set(
                                status=f"Live from {BLE_DEVICE_NAME} over Bluetooth.",
                                error=None,
                            )
                        else:
                            self._set(
                                status=(
                                    f"Live from {self.port} at {self.baud_rate} baud."
                                ),
                                error=None,
                            )
            except Exception as exc:
                link = "Bluetooth" if self.source_kind == "ble" else "Serial"
                self._set(
                    status=f"{link} error; retrying in {_RECONNECT_SECONDS:.0f}s",
                    error=f"{type(exc).__name__}: {exc}",
                )
            finally:
                with self._lock:
                    self._source = None
                if source is not None:
                    try:
                        source.close()
                    except Exception:
                        pass
            if not self._stop.is_set():
                with self._lock:
                    self._reconnects += 1
                time.sleep(_RECONNECT_SECONDS)

    def _maybe_vibrate(self) -> None:
        """Pulse the wearable once when this sitting interval's reminder fires."""
        with self._lock:
            summary = self.tracker.summary(time.monotonic())
            source = self._source
            interval = summary.interval_id
            fired = summary.reminder_fired
            already = self._vibrated_interval
        if not fired or source is None or already == interval:
            return
        try:
            source.write_line("VIBRATE")
        except Exception:
            return
        with self._lock:
            self._vibrated_interval = interval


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

    def current(self) -> _LiveReader | None:
        """The reader every open dashboard tab should display."""
        with self._lock:
            return self._reader

    def active_kind(self) -> str | None:
        """Source kind of the reader already running, if any."""
        with self._lock:
            if not self._key:
                return None
            kind = self._key[0]
        if kind in ("simulated", "ble", "serial"):
            return kind
        return None


@st.cache_resource(show_spinner=False)
def _pool(port: str, baud_rate: int) -> _LiveReaderPool:
    """One reader pool per (port, baud) for the life of the server process."""
    return _LiveReaderPool(port, baud_rate)


def _sidebar_source_index(active_kind: str | None) -> int:
    """Keep a new tab on the stream that is already running."""
    if active_kind == "ble":
        return 1
    if active_kind == "serial":
        return 2
    if active_kind == "simulated":
        return 0
    if SENSOR_SOURCE == "ble":
        return 1
    if SENSOR_SOURCE in ("esp32", "serial"):
        return 2
    return 0


def _current_snapshot() -> dict:
    reader = _pool(_PORT, _BAUD).current()
    return {} if reader is None else reader.snapshot()


def _choose_source() -> str:
    """Sidebar controls for the live data source (simulator or real serial)."""
    st.sidebar.header("Connection")
    labels = ["Simulator (demo)", "Wireless (BLE)", "Serial (ESP32)"]
    choice = st.sidebar.radio(
        "Source",
        labels,
        index=_sidebar_source_index(_pool(_PORT, _BAUD).active_kind()),
        help=(
            "Simulator streams a synthetic device feed so the dashboard works "
            "without hardware. Wireless reads the battery wearable over "
            "Bluetooth. Serial reads the ESP32-S3 over USB."
        ),
    )
    if choice == "Wireless (BLE)":
        st.sidebar.caption(
            f"Looks for Bluetooth device {BLE_DEVICE_NAME}. "
            "Keep the wearable powered and nearby."
        )
        return "ble"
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
    if choice == "ble":
        key = ("ble",)
        return _pool(_PORT, _BAUD).get(
            key,
            lambda: _LiveReader(_PORT, _BAUD, source_kind="ble"),
        )
    key = ("serial", _PORT, _BAUD)
    return _pool(_PORT, _BAUD).get(
        key,
        lambda: _LiveReader(_PORT, _BAUD, source_kind="serial"),
    )


def _finish_reading(prefix: str, trace, now: float, field: str, window: float):
    """Keep a click waiting until the reading window has passed, then store the average."""
    started = st.session_state.get(f"{prefix}_started")
    if started is None:
        return None
    previous = st.session_state.get(f"{prefix}_{field}")
    value, waiting = finish_click_measure(
        trace,
        float(started),
        now,
        window,
        field,
        previous=previous,
    )
    if waiting is not None:
        return waiting
    st.session_state[f"{prefix}_{field}"] = value
    st.session_state[f"{prefix}_ready"] = value is not None
    st.session_state[f"{prefix}_started"] = None
    return None


def _show_html(html: str) -> None:
    """Mount dashboard HTML inline, or in an iframe on older Streamlit."""
    render = getattr(st, "html", None)
    if render is not None:
        try:
            render(html)
            return
        except TypeError:
            pass
    st.components.v1.html(html, height=460, scrolling=False)


def _reading_counts(trends, heart_contact, skin_contact):
    """Activity tally behind the cards' suggestions, or None.

    Only a reading that needs a suggestion pays for the lookup, so a
    normal heart rate and skin response never touch the database on the
    half-second refresh.
    """
    if trends is None:
        return None
    bands = []
    if heart_contact is not False:
        bands.append(heart_rate_band(trends.bpm))
    if skin_contact is not False:
        bands.append(gsr_band(trends.gsr))
    if any(band not in (None, "normal") for band in bands):
        return activity_counts()
    return None


@st.fragment(run_every=_REFRESH_SECONDS)
def _render_activity_banner() -> None:
    """Button-started heart rate and GSR, live steps and sitting time.

    Heart rate waits 20 seconds, skin response waits 10 seconds, then
    each card shows that window's average. During an activity the cards
    keep updating from the device. Steps and sitting time keep updating.
    The reminder fires once per sitting interval (docs/MOVEMENT_SESSION.md).
    The pool can replace the reader when another tab changes source, so
    this always reads the current reader rather than one captured earlier.
    """
    reader = _pool(_PORT, _BAUD).current()
    if reader is None:
        st.session_state["hr_suggest"] = None
        st.session_state["gsr_suggest"] = None
        return
    warn_seconds = _break_reminder_seconds()
    snap = reader.snapshot()
    activity = snap["activity"]
    age = snap["last_line_ago"]
    source_kind = reader.source_kind
    link = connection_status(snap, source_kind=source_kind)
    st.markdown(render_connection_status(link), unsafe_allow_html=True)

    if snap["error"] and age is None:
        st.error(friendly_link_error(snap["error"]))

    now = time.monotonic()
    trace = snap.get("trace") or []
    skin_contact = skin_contact_state(trace, now)
    heart_contact = heart_contact_state(trace, now)
    held_skin = held_skin_measure(st.session_state.get("skin_gsr"), trace, now)
    if held_skin is None and st.session_state.get("skin_gsr") is not None:
        st.session_state["skin_gsr"] = None
        st.session_state["skin_ready"] = False
    held_heart = held_heart_measure(st.session_state.get("hr_bpm"), trace, now)
    if held_heart is None and st.session_state.get("hr_bpm") is not None:
        st.session_state["hr_bpm"] = None
        st.session_state["hr_ready"] = False
    monitoring = st.session_state.get("guide_stage") == "active"
    if monitoring:
        heart_waiting = None
        skin_waiting = None
        heart_roll = live_rolling_average(
            trace,
            now,
            window=_HEART_SECONDS,
            near_bpm=st.session_state.get("hr_live_bpm"),
        )
        skin_roll = live_rolling_average(trace, now, window=_SKIN_SECONDS)
        heart_bpm = None if heart_contact is False else heart_roll.bpm
        if heart_contact is False:
            st.session_state["hr_live_bpm"] = None
            st.session_state["hr_live_at"] = None
        else:
            held_live = held_display_bpm(
                heart_bpm,
                st.session_state.get("hr_live_bpm"),
                st.session_state.get("hr_live_at"),
                now,
            )
            if heart_bpm is not None:
                st.session_state["hr_live_bpm"] = heart_bpm
                st.session_state["hr_live_at"] = now
            heart_bpm = held_live
        skin_gsr = None if skin_contact is False else skin_roll.gsr
        trends = TenSecondTrends(
            bpm=heart_bpm,
            gsr=skin_gsr,
            steps=None,
            points=(),
        )
        heart_ready = heart_bpm is not None
        skin_ready = skin_gsr is not None
    else:
        heart_col, skin_col = st.columns(2)
        if heart_col.button("Heart rate", key="measure_heart"):
            st.session_state["hr_started"] = time.monotonic()
            st.session_state["hr_ready"] = False
        if skin_col.button("Skin response", key="measure_skin"):
            st.session_state["skin_started"] = time.monotonic()
            st.session_state["skin_ready"] = False
        heart_waiting = _finish_reading("hr", trace, now, "bpm", _HEART_SECONDS)
        skin_waiting = _finish_reading("skin", trace, now, "gsr", _SKIN_SECONDS)
        trends = None
        if st.session_state.get("hr_ready") or st.session_state.get("skin_ready"):
            trends = TenSecondTrends(
                bpm=st.session_state.get("hr_bpm") if st.session_state.get("hr_ready") else None,
                gsr=st.session_state.get("skin_gsr") if st.session_state.get("skin_ready") else None,
                steps=None,
                points=(),
            )
        heart_ready = bool(st.session_state.get("hr_ready"))
        skin_ready = bool(st.session_state.get("skin_ready"))
    counts = _reading_counts(trends, heart_contact, skin_contact)
    _show_html(
        render_trend_graphs(
            trends,
            steps=live_step_count(activity),
            sitting_seconds=live_sitting_seconds(activity),
            heart_waiting=heart_waiting,
            skin_waiting=skin_waiting,
            heart_ready=heart_ready,
            skin_ready=skin_ready,
            monitoring=monitoring,
            skin_contact=skin_contact,
            heart_contact=heart_contact,
            counts=counts,
        )
    )
    # The cards can only hold plain text (st.html sanitises scripts and
    # links away), so the clickable jumps live in Streamlit buttons
    # rendered by main() just below these cards.
    st.session_state["hr_suggest"] = (
        heart_rate_suggested_activity(trends.bpm, counts=counts)
        if trends is not None and heart_contact is not False
        else None
    )
    st.session_state["gsr_suggest"] = (
        gsr_suggested_activity(trends.gsr, counts=counts)
        if trends is not None and skin_contact is not False
        else None
    )

    if activity.data_status is not DataStatus.OK and age is not None:
        st.info(
            "Sensor data is not arriving. Missing data is left blank, "
            "not shown as zero."
        )

    reminder = break_reminder_text(reminder_fired=bool(activity.reminder_fired))
    if reminder:
        st.warning(reminder)
        spoken_key = f"break_spoken_{activity.interval_id}"
        if not st.session_state.get(spoken_key):
            st.session_state[spoken_key] = True
            st.components.v1.html(
                "<script>"
                "const line = new SpeechSynthesisUtterance("
                f"{BREAK_REMINDER_TEXT!r}"
                ");"
                "window.speechSynthesis.cancel();"
                "window.speechSynthesis.speak(line);"
                "</script>",
                height=0,
            )
    elif (
        activity.sedentary_seconds is not None
        and activity.data_status is DataStatus.OK
        and activity.sedentary_seconds >= warn_seconds * 0.8
        and activity.sedentary_seconds < warn_seconds
    ):
        st.info("A break reminder is coming up in a little bit.")


def main() -> None:
    st.set_page_config(
        page_title=PROJECT_NAME,
        layout="wide",
        initial_sidebar_state="collapsed",
    )
    st.markdown(PAGE_CSS, unsafe_allow_html=True)
    st.markdown(
        '<div class="mm-top">'
        f'<p class="mm-brand">{PROJECT_NAME}</p>'
        '<p class="mm-lead">Say how you feel, then follow a short guided pause.</p>'
        f'<p class="mm-user">Working as <b>{html.escape(current_user())}</b></p>'
        "</div>",
        unsafe_allow_html=True,
    )
    source_choice = _choose_source()
    if st.session_state.get("physiology_source") != source_choice:
        for key in (
            "hr_started",
            "skin_started",
            "hr_ready",
            "skin_ready",
            "hr_bpm",
            "skin_gsr",
            "hr_live_bpm",
            "hr_live_at",
        ):
            st.session_state[key] = None if key.endswith("started") or key.endswith(("bpm", "gsr")) else False
        st.session_state["physiology_source"] = source_choice
    if source_choice in ("serial", "ble"):
        st.markdown(
            '<p class="mm-quiet">A wellbeing prototype, not a medical device. '
            "Readings describe the sensor. They do not decide how you feel.</p>",
            unsafe_allow_html=True,
        )
    else:
        st.markdown(
            '<p class="mm-quiet">Demo mode. You can try an activity without the wearable. '
            "Nothing from this practice is saved.</p>",
            unsafe_allow_html=True,
        )

    _reader_for(source_choice)

    _render_activity_banner()

    suggested = list(
        dict.fromkeys(
            activity_id
            for activity_id in (
                st.session_state.get("hr_suggest"),
                st.session_state.get("gsr_suggest"),
            )
            if activity_id
        )
    )
    if suggested and st.session_state.get("guide_stage") != "active":
        for column, activity_id in zip(st.columns(len(suggested)), suggested):
            with column:
                st.button(
                    f"Start a {_ACTIVITY_NAMES.get(activity_id, activity_id)} session",
                    key=f"suggest_start_{activity_id}",
                    on_click=jump_to_activity,
                    args=(activity_id,),
                )

    def _open_guided_window():
        return guided_device_window(
            source_choice,
            port=_PORT,
            baud_rate=_BAUD,
            gate=_pool(_PORT, _BAUD),
        )

    render_guided_session(
        _open_guided_window,
        uses_device=source_choice in ("serial", "ble"),
        live_snapshot=_current_snapshot,
    )


if __name__ == "__main__":
    main()
