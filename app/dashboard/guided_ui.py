"""Guided-session UI for the MindMitra dashboard (Streamlit).

This is the interactive front door on top of the UI-free
:class:`~app.dashboard.service.DashboardService`.  The student:

    1. says **how they feel right now** (a self-reported feeling that maps
       to one of the configurable needs),
    2. presses **Start session**, and
    3. is walked through the recommended activity with a timed, on-screen
       guide - breathing activities animate and count each inhale/hold/
       exhale phase, other activities step through their instructions.

The timer/visual is a self-contained HTML+JS fragment so the animation runs
smoothly in the browser without re-running the Streamlit script on every
tick.  It is rendered with ``st.html`` (non-iframe) where available and
falls back to the iframe component on older Streamlit; all CSS is scoped to
``.mm-guided`` so it cannot leak into the rest of the app.  When finished,
the student gives brief feedback and the whole session is logged through the
service, keeping the subjective report and the physiological response
separate.

MindMitra is a wellbeing-support prototype, not a medical device
(docs/SAFETY_PRIVACY.md).  Feelings are self-reported; nothing here infers
a mental state from physiology.
"""

from __future__ import annotations

import base64
import json
import os
import sqlite3
import sys
import time
from contextlib import nullcontext
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import streamlit as st
import streamlit.components.v1 as components

from app.activities import build_guided_plan, pattern_label, pattern_names
from app.config import (
    ACTIVITIES,
    DATABASE_PATH,
    DEFAULT_FEELING,
    FEELINGS,
    GUIDED,
    RAW_DATA_DIR,
)
from app.pilot.consent import ConsentRequired, PilotSourceError, SHARED_STUDENT_ID
from app.dashboard.guided_capture import WindowSourceChanged, require_same_source
from app.dashboard.status import friendly_link_error
from app.dashboard.activity_tracker import format_duration
from app.dashboard.insights import build_session_insight, help_amount_sentence, trace_levels
from app.dashboard.session_trace import (
    collect_activity_samples,
    render_session_graph,
    session_trace_points,
)
from app.dashboard.service import DashboardService, StartedSession
from app.dashboard.suggestions import (
    activity_option_label,
    coverage,
    merge_counts,
    untried_exclusions,
)
from app.response import SubjectiveFeedback
from app.sensors.capture import CaptureError

_FEELING_KEYS = list(FEELINGS.keys())
_HELPED_OPTIONS = {
    "Yes, it helped": True,
    "A little": None,
    "Not really": False,
}
_PLAYER_FALLBACK_HEIGHT = 720


def chosen_student_id(*, choice: str, selected: str, new_id: str) -> str:
    """The id for this session: a saved one, or the new one just typed."""
    if choice == "new":
        return (new_id or "").strip()
    return (selected or "").strip()


def guided_start_mode(*, uses_device: bool, agreed: bool) -> str:
    """How Start is stored.

    A simulator run is always a ``demo``: the activity plays and nothing
    is written, even if the pilot box is checked. A wrist-device run is a
    ``pilot`` session only when that box is checked, and a ``device``
    session otherwise.
    """
    if not uses_device:
        return "demo"
    if agreed:
        return "pilot"
    return "device"


# ── service / database (shared for the life of the server process) ───


def _dashboard_classes():
    """The ``Database``, ``DashboardService`` and ``migrate`` in the files now.

    Streamlit keeps the first import of a module for the life of the
    process, and ``app.database`` binds ``Database`` once at import. A
    repository.py edited while the server runs would therefore hand
    ``_build_service`` the previous class - one without the newer
    methods, which is how the cancel path reached a ``Database`` with no
    ``discard_session``. Reloading the modules that define these classes
    is what makes a rebuilt service current; it also lets a demo start
    pass ``record`` after ``service.py`` has changed.
    """
    import importlib

    from app.database import repository as repository_module
    from app.database import schema as schema_module
    from app.dashboard import service as service_module

    importlib.reload(schema_module)
    importlib.reload(repository_module)
    importlib.reload(service_module)
    return (
        repository_module.Database,
        service_module.DashboardService,
        schema_module.migrate,
    )


def _service_cache_key() -> str:
    """What the shared service is built from: its database and its code.

    A cached service keeps the class it was constructed from, so any
    source under ``app/`` that changes while the server runs has to
    rebuild it - otherwise the picker keeps calling the methods the
    previous version had. The database path is part of the key for the
    same reason.
    """
    configured = os.environ.get("MINDMITRA_DB", DATABASE_PATH)
    root = Path(_ROOT) / "app"
    stamps = []
    for path in sorted(root.rglob("*.py")):
        try:
            stamps.append(f"{path.relative_to(root)}={path.stat().st_mtime_ns}")
        except OSError:
            continue
    return f"{configured}:" + ":".join(stamps)


@st.cache_resource(show_spinner=False)
def _build_service(source_key: str) -> DashboardService:
    """One ``DashboardService`` (and SQLite connection) per source.

    The database path defaults to ``app.config.DATABASE_PATH`` and can be
    overridden with the ``MINDMITRA_DB`` environment variable. ``source_key``
    is only a cache key; see ``_service_cache_key``.
    """
    configured = os.environ.get("MINDMITRA_DB", DATABASE_PATH)
    db_path = Path(configured)
    if not db_path.is_absolute():
        db_path = Path(_ROOT) / db_path
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    database_cls, service_cls, migrate_schema = _dashboard_classes()
    migrate_schema(conn)
    db = database_cls(str(db_path), conn=conn)
    try:
        return service_cls.with_advisor(db)
    except Exception:
        return service_cls(db)


def _service() -> DashboardService:
    """The shared service, rebuilt when its source or the DB changes."""
    return _build_service(_service_cache_key())


# ── session-state helpers ────────────────────────────────────────────

# One guided session's state. _reset() clears this when a new session
# starts, so nothing here may identify the student.
_DEFAULTS = {
    "guide_stage": "select",
    "guide_started": None,
    "guide_plan": None,
    "guide_pattern": None,
    "guide_started_at": None,
    "guide_completed": True,
    "guide_result": None,
    "guide_device": False,
    "guide_demo": False,
    "guide_before_samples": None,
    "guide_after_samples": None,
    "guide_session_samples": None,
    "guide_finished_at": None,
}

# Who is using MindMitra. Seeded once and then only changed by the
# student picking a different id - _reset() starts a new session, it
# does not change the user.
_IDENTITY_DEFAULTS = {"guide_student": "student"}

_LIVE_WINDOW_SECONDS = 30.0


def _init_state() -> None:
    for key, value in {**_DEFAULTS, **_IDENTITY_DEFAULTS}.items():
        st.session_state.setdefault(key, value)


def _reset() -> None:
    for key, value in _DEFAULTS.items():
        st.session_state[key] = value


def _feeling_for(activity_id: str) -> str:
    """A feeling whose need keeps the activity on the picker's list.

    The picker only offers activities for the selected feeling's need,
    so the jump has to pick a feeling that shows the suggested one. The
    default feeling wins whenever it already fits; otherwise the
    activity's own ``best_for`` need is preferred, then any need it
    suits.
    """
    item = next((a for a in ACTIVITIES if a["id"] == activity_id), None)
    if item is None:
        return DEFAULT_FEELING
    needs = set(item["needs"])
    if FEELINGS[DEFAULT_FEELING]["need"] in needs:
        return DEFAULT_FEELING
    for feeling, spec in FEELINGS.items():
        if spec["need"] in set(item.get("best_for") or ()):
            return feeling
    for feeling, spec in FEELINGS.items():
        if spec["need"] in needs:
            return feeling
    return DEFAULT_FEELING


def jump_to_activity(activity_id: str, *, minutes: int = 3) -> None:
    """Land on the session picker with an activity already chosen.

    The dashboard's high-reading suggestions call this so the student
    arrives at the picker with the feeling, the time and the suggested
    activity preselected; one click on Start session begins it. Any
    session already in progress is left first. An activity the picker
    cannot show (unknown id, or no fitting need) falls back to letting
    MindMitra choose.
    """
    _reset()
    feeling = _feeling_for(activity_id)
    need = FEELINGS[feeling]["need"]
    suitable = {item["id"] for item in ACTIVITIES if need in item["needs"]}
    st.session_state["guide_stage"] = "select"
    st.session_state["guide_feeling"] = feeling
    st.session_state["guide_minutes"] = min(15, max(1, int(minutes)))
    st.session_state["guide_activity_pick"] = (
        activity_id if activity_id in suitable else "auto"
    )


def activity_counts(student_id: str = "") -> dict:
    """Activity starts for one student, saved responses plus this run.

    Recorded responses only exist for saved sessions, so a demo run is
    counted from this browser session too - otherwise the picker and the
    reading suggestions would keep offering the same first activity. A
    database that cannot be read leaves the tally empty rather than
    blocking the picker.
    """
    who = str(student_id or "").strip() or st.session_state.get(
        "guide_student", "student"
    )
    saved: dict = {}
    try:
        saved = _service().db.activity_use_counts(who)
    except Exception:
        saved = {}
    return merge_counts(saved, st.session_state.get("activity_counts"))


def _note_activity_started(activity_id: str) -> None:
    """Count one started activity for this browser session.

    Called when a session begins so the next suggestion rotates to an
    activity the student has not tried yet, including on the simulator
    where nothing is written to the database.
    """
    if not activity_id:
        return
    counts = merge_counts(st.session_state.get("activity_counts"))
    counts[str(activity_id)] = counts.get(str(activity_id), 0) + 1
    st.session_state["activity_counts"] = counts


def _note_activity_cancelled(activity_id: str) -> None:
    """Give back the count a cancelled session took when it started.

    ``_note_activity_started`` tallies at start so the next suggestion
    rotates; a session that is cancelled never happened, so its tally
    goes back. Only this session's own tally is undone - a count that
    came from the database, or from an earlier session, is left alone.
    """
    if not activity_id:
        return
    counts = merge_counts(st.session_state.get("activity_counts"))
    key = str(activity_id)
    remaining = counts.get(key, 0) - 1
    if remaining > 0:
        counts[key] = remaining
    else:
        counts.pop(key, None)
    st.session_state["activity_counts"] = counts


def current_user() -> str:
    """Anonymous id this browser session is working as.

    Read from the picker's own controls when they are mounted, because
    they hold the id the student is typing or has chosen right now;
    ``guide_student`` is what the last session was actually logged
    under. The shared placeholder is what an untouched session falls
    back to. The controls are only ever read here, never written, so
    this cannot change what the picker shows.
    """
    ss = st.session_state
    if ss.get("guide_id_choice") == "new":
        draft = str(ss.get("guide_new_id") or "").strip()
    else:
        draft = str(ss.get("guide_saved_id") or "").strip()
    return draft or str(ss.get("guide_student") or SHARED_STUDENT_ID)


# ── public entry point ───────────────────────────────────────────────

def render_guided_session(
    open_window=None, *, uses_device: bool = False, live_snapshot=None
) -> None:
    """Render the whole guided-session flow for the current stage.

    ``open_window`` is a zero-argument context manager. For a serial
    sidebar choice it pauses the live reader and yields a device
    capture; for the simulator it yields None. ``uses_device`` only
    chooses the on-screen wording for the current sidebar choice.
    """
    _init_state()
    service = _service()
    stage = st.session_state["guide_stage"]

    if stage == "select":
        _render_select(
            service, open_window, uses_device=uses_device, live_snapshot=live_snapshot
        )
    elif stage == "active":
        _render_active(service, live_snapshot=live_snapshot)
    elif stage == "feedback":
        _render_feedback(service, open_window)
    elif stage == "history":
        _render_history(service)
    else:
        _render_summary()


def _window(open_window):
    """Open the sidebar's capture source, or no source when unset."""
    if open_window is None:
        return nullcontext(None)
    return open_window()


# ── stage: choose how you feel and start ─────────────────────────────

def _forget_id(service: DashboardService, student: str, *, erase: bool) -> None:
    student_id = student.strip()
    if not student_id or student_id == "student":
        st.warning("Enter the pseudonymous id first. The shared placeholder is refused.")
        return
    try:
        if erase:
            service.reset_student_history(student_id, raw_root=_raw_dir())
            st.success("That id and its sessions were deleted.")
        else:
            service.db.withdraw_student(student_id, raw_root=_raw_dir())
            st.success(
                "Sessions for that id were deleted. Consent is recorded as withdrawn."
            )
    except Exception as exc:
        st.warning(f"Could not update that id: {exc}")


def _pick_student(service: DashboardService) -> str:
    """Select a saved anonymous id, or type a new one.

    Every control keeps its value for the whole session. The picker is
    unmounted while a session runs, and without that the id would come
    back blank and the next session would fall back to the placeholder.
    A control that does come back blank is refilled from the id the last
    session used, so a lost widget value can never silently reselect the
    shared placeholder.
    """
    ss = st.session_state
    known = service.db.list_student_ids()
    current = str(ss.get("guide_student") or "").strip()
    if current == SHARED_STUDENT_ID:
        # The shared placeholder is not a chosen id, so it must not steer
        # the picker towards "Add a new student".
        current = ""
    if "guide_id_choice" not in ss:
        if current and current not in known:
            ss["guide_id_choice"] = "new"
        else:
            ss["guide_id_choice"] = "existing" if known else "new"
    choice = st.radio(
        "Anonymous student id",
        options=["existing", "new"],
        format_func=lambda key: (
            "Select a saved id" if key == "existing" else "Add a new student"
        ),
        horizontal=True,
        key="guide_id_choice",
        persist_state="session",
    )
    if choice == "new":
        if "guide_new_id" not in ss and current:
            ss["guide_new_id"] = current
        new_id = st.text_input(
            "New anonymous student id",
            placeholder="A short name only you recognise",
            key="guide_new_id",
            persist_state="session",
        )
        return chosen_student_id(choice="new", selected="", new_id=new_id)
    if not known:
        st.caption("No saved ids yet. Choose Add a new student.")
        return ""
    saved = ss.get("guide_saved_id")
    if saved not in known:
        ss.pop("guide_saved_id", None)
        if current in known:
            ss["guide_saved_id"] = current
    selected = st.selectbox(
        "Saved anonymous ids",
        options=known,
        key="guide_saved_id",
        persist_state="session",
    )
    return chosen_student_id(choice="existing", selected=selected, new_id="")


def _raw_dir() -> str:
    root = Path(RAW_DATA_DIR)
    if not root.is_absolute():
        root = _ROOT / root
    return str(root)


def _render_select(
    service: DashboardService, open_window, *, uses_device: bool, live_snapshot=None
) -> None:
    ss = st.session_state

    st.markdown("### How are you feeling right now?")
    st.caption(
        "If you need urgent help, stop and contact a person who can support you, "
        "such as campus counselling or a local emergency line."
    )

    feeling = st.radio(
        "Feeling",
        options=_FEELING_KEYS,
        index=_FEELING_KEYS.index(DEFAULT_FEELING),
        format_func=lambda key: FEELINGS[key]["label"],
        label_visibility="collapsed",
        horizontal=True,
        key="guide_feeling",
    )
    need = FEELINGS[feeling]["need"]

    minutes = st.slider("Time available (minutes)", 1, 15, 3, key="guide_minutes")

    candidates = service.activities_for(need, available_time_seconds=minutes * 60)

    with st.expander("Session details"):
        student = _pick_student(service)
        if student.strip():
            # Keep the id the page reports, the coverage caption and the
            # saved counts all pointing at the id the student just chose.
            ss["guide_student"] = student.strip()
        counts = activity_counts(student)
        agreed = st.checkbox(
            "I agree to take part in the consented pilot",
            help=(
                "On the simulator this box does not save anything. "
                "A pilot session needs Wireless (BLE) or Serial (ESP32) and reads the wrist device."
                if not uses_device
                else (
                    "Records consent as granted for this pseudonymous id. "
                    "A pilot session reads the wrist device."
                )
            ),
        )
        start_mode = guided_start_mode(uses_device=uses_device, agreed=agreed)
        if start_mode == "demo":
            st.caption("Demo sessions are not saved.")
        elif start_mode == "pilot":
            st.caption(
                "This session is saved under the id above, with your answer kept "
                "separate from the sensor window."
            )
        options = ["auto", *[a.activity_id for a in candidates]]
        if ss.get("guide_activity_pick") not in options:
            ss["guide_activity_pick"] = "auto"
        choice_labels = {"auto": "Let MindMitra choose for me"}
        for activity in candidates:
            choice_labels[activity.activity_id] = activity_option_label(
                activity.name, counts, activity.activity_id
            )
        pick = st.selectbox(
            "Preferred activity (optional)",
            options=options,
            format_func=lambda key: choice_labels[key],
            key="guide_activity_pick",
        )
        # "Let MindMitra choose" must keep walking through the catalogue,
        # otherwise a student who repeats the first activity never sees the
        # coverage count above move.
        excluded = (
            untried_exclusions([a.activity_id for a in candidates], counts)
            if pick == "auto"
            else ()
        )
        if student.strip() and st.button("Past sessions", key="open_history_select"):
            st.session_state["guide_report_student"] = student.strip()
            st.session_state["guide_stage"] = "history"
            st.rerun()
        with st.expander("Leave the pilot"):
            st.caption(
                "Withdraw deletes that id's sessions and keeps the id marked as withdrawn. "
                "Erase also removes the id."
            )
            leave_col, erase_col = st.columns(2)
            if leave_col.button("Withdraw this id"):
                _forget_id(service, student, erase=False)
            if erase_col.button("Erase this id"):
                _forget_id(service, student, erase=True)

    # Rendered from the chosen id's own counts, so the number is the one
    # the next session will be logged under.
    tried, total = coverage(counts)
    if tried >= total:
        st.caption("You have tried every activity at least once.")
    else:
        st.caption(
            f"You have tried {tried} of {total} activities. "
            "Try each one at least once."
        )
        if candidates and all(counts.get(a.activity_id) for a in candidates):
            st.caption(
                "Every activity this feeling offers has been tried, so the "
                "count will not move here. Pick a different feeling to reach "
                "the rest."
            )

    if st.button("Start session", type="primary"):
        before_samples = _recent_samples(live_snapshot)
        preferences = () if pick == "auto" else (pick,)
        student_id = student.strip()
        start_mode = guided_start_mode(uses_device=uses_device, agreed=agreed)
        if not student_id and start_mode != "pilot":
            student_id = "student"
        if not student_id:
            st.warning("Select a saved id, or add a new student.")
            return
        if start_mode == "pilot" and student_id == "student":
            st.warning(
                "Choose a pseudonymous id for the pilot. "
                "The shared placeholder is refused."
            )
            return
        spinner = (
            "Reading the wrist device..."
            if start_mode != "demo"
            else "Choosing an activity..."
        )
        with st.spinner(spinner):
            try:
                with _window(open_window) as source:
                    if start_mode == "pilot":
                        service.db.set_consent(student_id, "granted")
                        started = service.start_session(
                            student_id=student_id,
                            need=need,
                            available_time_seconds=minutes * 60,
                            preferences=preferences,
                            exclude=excluded,
                            context={"feeling": feeling},
                            pre_scenario="normal",
                            seed=42,
                            consent_required=True,
                            source=source,
                        )
                    elif start_mode == "demo":
                        started = service.start_session(
                            student_id=student_id,
                            need=need,
                            available_time_seconds=minutes * 60,
                            preferences=preferences,
                            exclude=excluded,
                            context={"feeling": feeling},
                            pre_scenario="normal",
                            seed=42,
                            record=False,
                            source=source,
                        )
                    else:
                        started = service.start_session(
                            student_id=student_id,
                            need=need,
                            available_time_seconds=minutes * 60,
                            preferences=preferences,
                            exclude=excluded,
                            context={"feeling": feeling},
                            pre_scenario="normal",
                            seed=42,
                            source=source,
                        )
            except (ConsentRequired, PilotSourceError) as exc:
                st.warning(str(exc))
                if agreed:
                    st.caption("Consent is recorded as granted. No session was logged.")
                return
            except CaptureError as exc:
                st.warning(friendly_link_error(str(exc)))
                if agreed:
                    st.caption("Consent is recorded as granted. No session was logged.")
                return
        if started.activity is None:
            st.warning("No activity matched that time. Try allowing a little longer.")
            return

        _note_activity_started(started.activity_id)

        ss["guide_student"] = student.strip() or "student"
        ss["guide_before_samples"] = before_samples
        ss["guide_after_samples"] = None
        ss["guide_session_samples"] = []
        ss["guide_finished_at"] = None
        ss["guide_device"] = source is not None
        ss["guide_demo"] = start_mode == "demo"
        ss["guide_started"] = started
        ss["guide_pattern"] = None
        ss["guide_plan"] = build_guided_plan(
            started.activity,
            duration_seconds=started.suggested_duration_seconds(),
        )
        ss["guide_pattern"] = ss["guide_plan"].pattern
        ss["guide_started_at"] = time.monotonic()
        ss["guide_completed"] = False
        ss["guide_stage"] = "active"
        st.rerun()


# ── stage: follow the guided activity ────────────────────────────────

def _render_active(service: DashboardService, live_snapshot=None) -> None:
    ss = st.session_state
    started: StartedSession = ss["guide_started"]
    activity = started.activity
    if activity is None:
        _reset()
        st.rerun()
        return

    st.markdown(f"### {activity.name}")
    if ss.get("guide_demo"):
        st.caption("Demo only. This practice is not saved.")
    st.caption(started.recommendation.reason)
    if activity.instructions:
        st.info(activity.instructions)
    notes = []
    if activity.safety_notes:
        notes.append(f"Safety: {activity.safety_notes}")
    if activity.accessibility:
        notes.append(f"Accessibility: {activity.accessibility}")
    if notes:
        st.caption("  |  ".join(notes))

    pace_choices = list(GUIDED.get("choice_patterns") or pattern_names())
    if ss["guide_plan"].is_breathing and ss.get("guide_pattern") in pace_choices:
        names = pace_choices
        current = ss["guide_pattern"] if ss["guide_pattern"] in names else names[0]
        chosen = st.radio(
            "Breathing pace",
            options=names,
            index=names.index(current),
            format_func=pattern_label,
            horizontal=True,
        )
        if chosen != ss["guide_pattern"]:
            ss["guide_pattern"] = chosen
            ss["guide_plan"] = build_guided_plan(
                activity,
                duration_seconds=started.suggested_duration_seconds(),
                pattern=chosen,
            )
            st.rerun()

    plan = ss["guide_plan"]
    minutes = plan.total_seconds / 60
    length = f"{minutes:.0f} min" if minutes >= 1 else f"{plan.total_seconds:.0f} s"
    st.caption(f"About {length} of guided practice. Follow the on-screen guide.")
    _render_activity_monitor(live_snapshot)

    _render_player(
        _player_html(plan, int(GUIDED.get("countdown_seconds", 3))),
        height=_PLAYER_FALLBACK_HEIGHT,
    )

    done_col, cancel_col = st.columns([2, 1])
    if done_col.button("Finished, give feedback", type="primary"):
        finished_at = time.monotonic()
        ss["guide_finished_at"] = finished_at
        ss["guide_session_samples"] = _collect_session_samples(
            live_snapshot,
            ss.get("guide_session_samples"),
            started_at=ss.get("guide_started_at"),
            ended_at=finished_at,
        )
        ss["guide_after_samples"] = _recent_samples(
            live_snapshot, not_before=ss.get("guide_started_at")
        )
        ss["guide_completed"] = True
        ss["guide_stage"] = "feedback"
        st.rerun()
    if cancel_col.button("Cancel session"):
        service.discard_session(started)
        _note_activity_cancelled(started.activity_id)
        _reset()
        st.rerun()


# ── stage: brief feedback ────────────────────────────────────────────

def _render_feedback(service: DashboardService, open_window) -> None:
    ss = st.session_state
    st.markdown("### How was that?")
    st.caption(
        "Your answer says whether it helped. The summary puts that next to "
        "how heart rate and skin response changed."
    )

    helped_label = st.radio(
        "Did this help?", options=list(_HELPED_OPTIONS.keys()), horizontal=True
    )
    rating = st.slider("How do you feel now? (0 = low, 10 = good)", 0, 10, 6)
    notes = st.text_area("Anything you noticed (optional)")

    finish_label = (
        "Finish demo" if ss.get("guide_demo") else "Finish and log session"
    )
    if st.button(finish_label, type="primary"):
        feedback = SubjectiveFeedback(
            helped=_HELPED_OPTIONS[helped_label],
            rating=rating / 10.0,
            notes=notes.strip(),
        )
        _finish(
            service,
            open_window,
            completed=ss["guide_completed"],
            feedback=feedback,
        )
        st.session_state["guide_stage"] = "summary"
        st.rerun()


# ── stage: summary ───────────────────────────────────────────────────

def _render_summary() -> None:
    ss = st.session_state
    service = _service()
    result = ss.get("guide_result")

    if ss.get("guide_demo"):
        st.success("Demo finished. Nothing was saved.")
    else:
        st.success("Session logged.")
    if result is not None:
        _render_insight(service, result)
    student_id = ss.get("guide_student") or ""
    if student_id and st.button("Past sessions", key="open_history_summary"):
        st.session_state["guide_report_student"] = student_id
        st.session_state["guide_stage"] = "history"
        st.rerun()
    st.divider()
    st.subheader("Your data")
    student_id = ss.get("guide_student") or "student"
    col_exp, col_reset = st.columns(2)
    with col_exp:
        try:
            csv_data = service.export_student_csv(student_id)
            st.download_button(
                "Export my data (CSV)",
                data=csv_data,
                file_name=f"mindmitra_{student_id}_data.csv",
                mime="text/csv",
            )
        except Exception as exc:
            st.caption(f"Export unavailable: {exc}")
    with col_reset:
        if st.button("Reset my history"):
            try:
                service.reset_student_history(student_id, raw_root=_raw_dir())
                st.success("Your history has been deleted.")
                _reset()
                st.rerun()
            except Exception as exc:
                st.warning(f"Could not reset history: {exc}")
        if st.button("Withdraw from the pilot"):
            try:
                service.db.withdraw_student(student_id, raw_root=_raw_dir())
                st.success(
                    "Your sessions were deleted. Consent is recorded as withdrawn."
                )
                _reset()
                st.rerun()
            except Exception as exc:
                st.warning(f"Could not withdraw: {exc}")
    if st.button("Start another session", type="primary"):
        _reset()
        st.rerun()


def _render_history(service: DashboardService) -> None:
    """A separate screen of past-session cards for the chosen student."""
    student_id = (st.session_state.get("guide_report_student") or "").strip()
    if st.button("Back", key="history_back"):
        st.session_state["guide_stage"] = "select"
        st.rerun()
    if not student_id:
        st.info("Choose a saved student id first.")
        return
    try:
        report = service.student_report(student_id)
    except Exception as exc:
        st.warning(f"Report unavailable: {exc}")
        return
    from app.dashboard.history_report import history_screen_html

    _render_player(history_screen_html(student_id, report), height=640)


def _window_level(window, group: str, field: str):
    """A feature value, or None when that window has no usable number."""
    if window is None:
        return None
    feature = getattr(getattr(window, group), field)
    if not getattr(feature, "available", False):
        return None
    return feature.value


@st.fragment(run_every=0.5)
def _render_activity_monitor(live_snapshot) -> None:
    """Keep collecting device readings while the activity is running."""
    ss = st.session_state
    ss["guide_session_samples"] = _collect_session_samples(
        live_snapshot,
        ss.get("guide_session_samples"),
        started_at=ss.get("guide_started_at"),
    )
    st.caption(
        "The device is being read throughout this activity. "
        "After you finish, a graph shows how the readings changed."
    )


def _collect_session_samples(
    live_snapshot,
    existing,
    *,
    started_at,
    ended_at=None,
) -> list:
    """Copy new live samples into the activity trace."""
    started = 0.0 if started_at is None else float(started_at)
    if live_snapshot is None:
        return list(existing or [])
    try:
        snap = live_snapshot() or {}
    except Exception:
        return list(existing or [])
    return collect_activity_samples(
        existing or [],
        snap.get("trace") or [],
        started_at=started,
        ended_at=ended_at,
    )


def _recent_samples(live_snapshot, *, not_before: float | None = None) -> list:
    """Samples from the live graphs over the last 30 seconds.

    ``not_before`` keeps the end-of-activity window from overlapping the
    readings taken just before the activity started.
    """
    if live_snapshot is None:
        return []
    try:
        snap = live_snapshot() or {}
    except Exception:
        return []
    trace = list(snap.get("trace") or [])
    if not trace:
        return []
    now = time.monotonic()
    start = now - _LIVE_WINDOW_SECONDS
    if not_before is not None:
        start = max(start, float(not_before))
    kept = []
    for row in trace:
        try:
            stamp = float(row.get("t"))
        except (TypeError, ValueError):
            continue
        if start <= stamp <= now:
            kept.append(row)
    return kept


def _live_or_window(samples, window_before, window_after, field: str):
    """Prefer the live-graph window when this session captured one."""
    if samples is None:
        return window_before, window_after
    before_samples, after_samples = samples
    if not before_samples and not after_samples:
        return window_before, window_after
    before = trace_levels(before_samples)
    after = trace_levels(after_samples)
    return getattr(before, field), getattr(after, field)


def _render_insight(service: DashboardService, result) -> None:
    """Before/after readings, the student's answer, and past help."""
    analysis = result.analysis
    activity = result.started.activity
    activity_name = activity.name if activity is not None else result.activity_id
    student_id = result.student_id
    try:
        history = [
            row
            for row in service.history(student_id, limit=50)
            if row["response_id"] != result.response_id
        ]
    except Exception:
        history = []
    names = {}
    for row in history:
        activity_id = row["activity_id"]
        if activity_id in names:
            continue
        match = service.catalog.get(activity_id)
        names[activity_id] = match.name if match is not None else activity_id
    ss = st.session_state
    live_samples = (ss.get("guide_before_samples"), ss.get("guide_after_samples"))
    heart_before, heart_after = _live_or_window(
        live_samples,
        _window_level(result.started.pre_window, "heart_rate", "median_bpm"),
        _window_level(result.post_window, "heart_rate", "median_bpm"),
        "heart",
    )
    gsr_before, gsr_after = _live_or_window(
        live_samples,
        _window_level(result.started.pre_window, "gsr", "median_adc"),
        _window_level(result.post_window, "gsr", "median_adc"),
        "gsr",
    )
    steps_before, steps_after = _live_or_window(
        live_samples, None, None, "steps"
    )
    used_live = bool(live_samples[0] or live_samples[1])
    insight = build_session_insight(
        activity_name=activity_name,
        activity_id=result.activity_id,
        helped=analysis.subjective.helped,
        heart_before=heart_before,
        heart_after=heart_after,
        gsr_before=gsr_before,
        gsr_after=gsr_after,
        comparison_steady=bool(analysis.physiological.reliable),
        history=history,
        activity_names=names,
        steps_before=None if steps_before is None else int(steps_before),
        steps_after=None if steps_after is None else int(steps_after),
    )

    st.markdown(f"### {activity_name}")
    st.markdown("#### How much this helped")
    st.markdown(
        help_amount_sentence(
            analysis.subjective.helped,
            analysis.subjective.rating,
        )
    )
    if analysis.duration_seconds:
        st.caption(f"About {format_duration(analysis.duration_seconds)}.")

    started_at = ss.get("guide_started_at")
    finished_at = ss.get("guide_finished_at") or time.monotonic()
    samples = ss.get("guide_session_samples") or []
    if started_at is None:
        points = ()
        duration = 0.0
    else:
        duration = max(0.0, float(finished_at) - float(started_at))
        points = session_trace_points(
            samples,
            started_at=float(started_at),
            ended_at=float(finished_at),
        )
    _render_player(render_session_graph(points, duration_seconds=duration), height=420)

    st.markdown("#### Before and after")
    if used_live:
        st.caption(
            "The graph is the activity itself. These numbers compare "
            "the 30 seconds before you started with the last 30 seconds."
        )
    if insight.steps_sentence:
        heart_col, gsr_col, steps_col = st.columns(3)
        steps_col.markdown(insight.steps_sentence)
    else:
        heart_col, gsr_col = st.columns(2)
    heart_col.markdown(insight.heart_sentence)
    gsr_col.markdown(insight.gsr_sentence)

    st.markdown("#### What has helped you before")
    if insight.past:
        for item in insight.past:
            st.markdown(
                f"{item.activity_name} helped "
                f"{item.helped_count} of {item.tried_count} times."
            )
    else:
        st.markdown(insight.past_sentence)

    if insight.lines:
        st.markdown("#### Insight")
        for line in insight.lines:
            st.markdown(line)


# ── internal helpers ─────────────────────────────────────────────────

def _finish(
    service: DashboardService,
    open_window,
    *,
    completed: bool,
    feedback: SubjectiveFeedback,
) -> None:
    """Run the post window and log the session; keep the DB consistent."""
    ss = st.session_state
    started: StartedSession = ss["guide_started"]
    if started is None:
        return
    elapsed = int(max(0.0, time.monotonic() - (ss["guide_started_at"] or time.monotonic())))
    spinner = (
        st.spinner("Reading the wrist device...")
        if ss.get("guide_device")
        else nullcontext()
    )
    try:
        with spinner:
            with _window(open_window) as source:
                source = require_same_source(bool(ss.get("guide_device")), source)
                completed_session = service.finish_session(
                    started,
                    source=source,
                    post_scenario="relaxation",
                    feedback=feedback,
                    completed=completed,
                    duration_seconds=elapsed,
                    seed=42,
                )
    except WindowSourceChanged as exc:
        st.warning(str(exc))
        return
    except Exception as exc:  # never crash the UI on a logging problem
        st.warning(f"Session could not be logged: {type(exc).__name__}: {exc}")
        return
    ss["guide_result"] = completed_session


def _render_player(html: str, *, height: int) -> None:
    """Render the HTML player, preferring the non-iframe ``st.html`` API."""
    render = getattr(st, "html", None)
    if render is not None:
        try:
            render(html, unsafe_allow_javascript=True)
            return
        except TypeError:
            # Older Streamlit without ``unsafe_allow_javascript``.
            pass
    components.html(html, height=height, scrolling=False)


# ── HTML player (self-contained timer + animation) ───────────────────

_GUIDE_IMAGES = os.path.join(os.path.dirname(__file__), "guide_images")


def _step_picture(figure_id: str) -> str:
    """Base64 JPEG for one instruction, falling back to the activity poster."""
    figure_id = figure_id or ""
    names = [figure_id.replace(":", "_")]
    if ":" in figure_id:
        names.append(figure_id.split(":", 1)[0])
    for name in names:
        path = os.path.join(_GUIDE_IMAGES, f"{name}.jpg")
        if os.path.isfile(path):
            with open(path, "rb") as handle:
                return base64.b64encode(handle.read()).decode("ascii")
    return ""


def _player_html(plan, countdown_seconds: int) -> str:
    steps = [step.to_dict() for step in plan.steps]
    figures = {}
    for step in steps:
        figure = step.get("figure") or ""
        if figure and figure not in figures:
            figures[figure] = _step_picture(figure)
    payload = {
        "name": plan.name,
        "is_breathing": plan.is_breathing,
        "cycles": plan.cycles,
        "total_seconds": plan.total_seconds,
        "countdown_seconds": countdown_seconds,
        "steps": steps,
        "figures": figures,
    }
    data = json.dumps(payload).replace("</", "<\\/")
    return _PLAYER_TEMPLATE.replace("__PLAN__", data)


# NOTE: styles are scoped under ``.mm-guided`` and element ids are prefixed
# with ``mmg_`` so this fragment is safe to inline into the app document.
_PLAYER_TEMPLATE = r"""
<div class="mm-guided">
  <style>
    .mm-guided { background:#f4f7f5; color:#1b2c29; border:1px solid #d3dfda;
      border-radius:20px; padding:16px 16px 20px; text-align:center; box-sizing:border-box;
      font-family:"Nunito Sans", "Segoe UI", sans-serif; }
    .mm-guided .mmg-meta { font-size:13px; letter-spacing:0; text-transform:none; color:#4d635e; }
    .mm-guided .mmg-stage { min-height:240px; display:flex; align-items:center; justify-content:center; gap:16px; flex-wrap:wrap; }
    .mm-guided .mmg-figure { width:min(420px, 100%); flex:1 1 280px; }
    .mm-guided .mmg-figure img { width:100%; height:auto; display:block; border-radius:12px; background:#f3eadf; }
    .mm-guided .mmg-ring { width:196px; height:196px; border-radius:50%; display:flex; align-items:center;
      justify-content:center; background:radial-gradient(circle, rgba(255,255,255,.06), rgba(255,255,255,0) 70%); }
    .mm-guided .mmg-circle { width:152px; height:152px; border-radius:50%; display:flex; align-items:center;
      justify-content:center; will-change:transform; box-shadow:0 0 46px rgba(76,139,245,.28);
      background:radial-gradient(circle at 30% 30%, #8ab6ff, #3f6fd1); transform:scale(.72); }
    .mm-guided .mmg-count { font-size:46px; font-weight:700; color:#fff; text-shadow:0 2px 8px rgba(0,0,0,.25); }
    .mm-guided .mmg-label { font-size:26px; font-weight:700; min-height:34px; color:#1b2c29; }
    .mm-guided .mmg-label.mmg-small { font-size:18px; font-weight:600; color:#1b2c29; line-height:1.35; min-height:50px; }
    .mm-guided .mmg-hint { color:#4d635e; font-size:14px; margin-top:6px; min-height:20px; }
    .mm-guided .mmg-progress { height:8px; background:#d3dfda; border-radius:999px; overflow:hidden;
      margin:16px 4px; }
    .mm-guided .mmg-bar { height:100%; width:0%; border-radius:999px;
      background:#0d6e64; transition:width .18s linear; }
    .mm-guided .mmg-start { background:#0d6e64; color:#fff; border:0; border-radius:999px; padding:11px 22px;
      font-size:15px; font-weight:700; cursor:pointer; }
    .mm-guided .mmg-start:disabled { opacity:.55; cursor:default; }
  </style>
  <div class="mmg-meta" id="mmg_meta"></div>
  <div class="mmg-stage"><div class="mmg-figure"><img id="mmg_photo" alt=""></div><div class="mmg-ring"><div class="mmg-circle" id="mmg_circle"><div class="mmg-count" id="mmg_count">3</div></div></div></div>
  <div class="mmg-label" id="mmg_label">Get ready</div>
  <div class="mmg-hint" id="mmg_hint">Press start when you are ready.</div>
  <div class="mmg-progress"><div class="mmg-bar" id="mmg_bar"></div></div>
  <button class="mmg-start" id="mmg_start">Start guided session</button>
</div>
<script>
(function () {
  var PLAN = __PLAN__;
  var steps = PLAN.steps || [];
  var pre = PLAN.countdown_seconds || 0;
  var runTotal = steps.reduce(function (a, s) { return a + Number(s.seconds); }, 0);
  var totalAll = pre + runTotal;

  var photo = document.getElementById('mmg_photo');
  var circle = document.getElementById('mmg_circle');
  var count = document.getElementById('mmg_count');
  var label = document.getElementById('mmg_label');
  var hint = document.getElementById('mmg_hint');
  var bar = document.getElementById('mmg_bar');
  var meta = document.getElementById('mmg_meta');
  var startBtn = document.getElementById('mmg_start');
  if (!circle || !startBtn) { return; }

  var COLOR_IN = 'radial-gradient(circle at 30% 30%, #7be3a3, #2f9e5f)';
  var COLOR_OUT = 'radial-gradient(circle at 30% 30%, #8ab6ff, #3f6fd1)';
  var COLOR_TASK = 'radial-gradient(circle at 30% 30%, #d3c0ff, #7d5fd1)';

  meta.textContent = (PLAN.is_breathing ? (PLAN.cycles + ' cycles') : (steps.length + ' steps'))
    + '  \u00b7  ' + (runTotal >= 60 ? Math.round(runTotal / 60) + ' min' : Math.round(runTotal) + ' s');

  var running = false, startTs = 0, idx = -1, audioCtx = null;

  function beep(freq) {
    try {
      var Ctx = window.AudioContext || window.webkitAudioContext;
      if (!Ctx) return;
      if (!audioCtx) audioCtx = new Ctx();
      var ac = audioCtx;
      var o = ac.createOscillator(), g = ac.createGain();
      o.type = 'sine'; o.frequency.value = freq;
      var t = ac.currentTime;
      g.gain.setValueAtTime(0.0001, t);
      g.gain.exponentialRampToValueAtTime(0.05, t + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, t + 0.30);
      o.connect(g); g.connect(ac.destination);
      o.start(t); o.stop(t + 0.32);
    } catch (e) {}
  }

  function setCircle(scale, color, dur) {
    circle.style.transition = 'transform ' + dur + 's ease-in-out, background ' + dur + 's linear';
    circle.style.transform = 'scale(' + scale + ')';
    circle.style.background = color;
  }

  function showFigure(id) {
    if (!photo || !PLAN.figures) return;
    var raw = PLAN.figures[id] || '';
    if (!raw && steps.length) raw = PLAN.figures[steps[0].figure] || '';
    if (!raw) return;
    photo.src = 'data:image/jpeg;base64,' + raw;
  }

  function setIdle() {
    label.classList.remove('mmg-small');
    label.textContent = 'Get ready';
    hint.textContent = 'Press start when you are ready. The picture shows what to do.';
    if (steps.length) showFigure(steps[0].figure);
    count.textContent = pre || 3;
    bar.style.width = '0%';
    circle.style.transition = 'transform .5s ease';
    circle.style.transform = 'scale(0.72)';
    circle.style.background = COLOR_OUT;
  }

  function applyStep(i) {
    var s = steps[i];
    label.textContent = s.label;
    label.classList.toggle('mmg-small', s.kind === 'instruction');
    showFigure(s.figure);
    if (photo) photo.alt = s.label;
    if (s.kind === 'inhale') { hint.textContent = 'In through your nose. Follow the picture.'; setCircle(1.0, COLOR_IN, s.seconds); beep(523.25); }
    else if (s.kind === 'exhale') { hint.textContent = 'Out slowly. Follow the picture.'; setCircle(0.55, COLOR_OUT, s.seconds); beep(392); }
    else if (s.kind === 'hold') { hint.textContent = 'Hold gently. Follow the picture.'; circle.style.transition = 'none'; beep(440); }
    else { hint.textContent = 'Do what the picture shows.'; setCircle(0.72, COLOR_TASK, s.seconds); beep(330); }
  }

  function finish() {
    running = false;
    count.textContent = '0';
    label.classList.remove('mmg-small');
    label.textContent = 'Session complete';
    hint.textContent = 'Well done. Continue below to log how it went.';
    bar.style.width = '100%';
    circle.style.transition = 'transform .6s ease';
    circle.style.transform = 'scale(0.72)';
    startBtn.disabled = false;
    startBtn.textContent = 'Replay';
    beep(660);
  }

  function tick(now) {
    if (!running) return;
    var el = (now - startTs) / 1000;

    if (el < pre) {
      if (idx !== -100) {
        idx = -100;
        label.classList.remove('mmg-small');
        label.textContent = 'Get ready';
        hint.textContent = 'Settle in and follow the picture.';
        setCircle(0.72, COLOR_OUT, pre || 1);
      }
      count.textContent = Math.max(1, Math.ceil(pre - el));
      bar.style.width = (el / totalAll * 100) + '%';
      requestAnimationFrame(tick);
      return;
    }

    var t = el - pre;
    if (t >= runTotal) { finish(); return; }

    var acc = 0, cur = 0;
    for (var i = 0; i < steps.length; i++) {
      if (t < acc + Number(steps[i].seconds)) { cur = i; break; }
      acc += Number(steps[i].seconds);
      cur = i;
    }
    if (cur !== idx) { idx = cur; applyStep(cur); }
    var remain = (acc + Number(steps[cur].seconds)) - t;
    count.textContent = Math.max(0, Math.ceil(remain));
    bar.style.width = (el / totalAll * 100) + '%';
    requestAnimationFrame(tick);
  }

  startBtn.addEventListener('click', function () {
    if (running) return;
    running = true; idx = -1;
    startBtn.disabled = true;
    startBtn.textContent = 'Playing...';
    bar.style.width = '0%';
    startTs = performance.now();
    requestAnimationFrame(tick);
  });

  setIdle();
})();
</script>
"""
