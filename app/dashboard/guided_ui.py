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
    DATABASE_PATH,
    DEFAULT_FEELING,
    FEELINGS,
    GUIDED,
    NEEDS,
    RAW_DATA_DIR,
)
from app.pilot.consent import ConsentRequired, PilotSourceError
from app.dashboard.guided_capture import WindowSourceChanged, require_same_source
from app.dashboard.service import DashboardService, StartedSession
from app.database import Database
from app.database.schema import migrate
from app.response import SubjectiveFeedback
from app.sensors.capture import CaptureError

_FEELING_KEYS = list(FEELINGS.keys())
_HELPED_OPTIONS = {
    "Yes, it helped": True,
    "A little": None,
    "Not really": False,
}
_PLAYER_FALLBACK_HEIGHT = 560


# ── service / database (shared for the life of the server process) ───

@st.cache_resource(show_spinner=False)
def _service() -> DashboardService:
    """One ``DashboardService`` (and SQLite connection) per server process.

    The database path defaults to ``app.config.DATABASE_PATH`` and can be
    overridden with the ``MINDMITRA_DB`` environment variable.
    """
    configured = os.environ.get("MINDMITRA_DB", DATABASE_PATH)
    db_path = Path(configured)
    if not db_path.is_absolute():
        db_path = Path(_ROOT) / db_path
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    migrate(conn)
    db = Database(str(db_path), conn=conn)
    try:
        return DashboardService.with_advisor(db)
    except Exception:
        return DashboardService(db)


# ── session-state helpers ────────────────────────────────────────────

_DEFAULTS = {
    "guide_stage": "select",
    "guide_started": None,
    "guide_plan": None,
    "guide_pattern": None,
    "guide_started_at": None,
    "guide_completed": True,
    "guide_result": None,
    "guide_student": "student",
    "guide_device": False,
}


def _init_state() -> None:
    for key, value in _DEFAULTS.items():
        st.session_state.setdefault(key, value)


def _reset() -> None:
    for key, value in _DEFAULTS.items():
        st.session_state[key] = value


# ── public entry point ───────────────────────────────────────────────

def render_guided_session(open_window=None, *, uses_device: bool = False) -> None:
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
        _render_select(service, open_window, uses_device=uses_device)
    elif stage == "active":
        _render_active(service, open_window)
    elif stage == "feedback":
        _render_feedback(service, open_window)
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


def _raw_dir() -> str:
    root = Path(RAW_DATA_DIR)
    if not root.is_absolute():
        root = _ROOT / root
    return str(root)


def _render_select(service: DashboardService, open_window, *, uses_device: bool) -> None:
    ss = st.session_state

    st.caption(
        "If you are in serious distress, stop here and contact a person who "
        "can help: your institution's counselling or health service, or a "
        "local emergency line. MindMitra cannot handle a crisis. Leave crisis "
        "details out of the notes box."
    )
    st.markdown("#### How are you feeling right now?")
    st.caption(
        "Pick what fits best. This is self-reported. MindMitra uses your "
        "answer as the need. It is a wellbeing prototype, and it is a support "
        "tool rather than a medical device."
    )

    feeling = st.radio(
        "Feeling",
        options=_FEELING_KEYS,
        index=_FEELING_KEYS.index(DEFAULT_FEELING),
        format_func=lambda key: FEELINGS[key]["label"],
        label_visibility="collapsed",
    )
    need = FEELINGS[feeling]["need"]
    st.caption(f"Guided toward: **{NEEDS[need]['label']}**")

    col_time, col_id = st.columns([3, 2])
    minutes = col_time.slider("Time available (minutes)", 1, 15, 3)
    student = col_id.text_input("Anonymous student id", value=ss["guide_student"])
    agreed = st.checkbox(
        "I agree to take part in the consented pilot",
        help=(
            "Records consent as granted for this pseudonymous id. "
            "A pilot session reads the wrist device."
        ),
    )
    if agreed and uses_device:
        st.caption(
            "Consent applies to the id above. This session reads the wrist "
            "device. The live view pauses while each sensor window is "
            "captured, then resumes. A session stores the need you pick, the "
            "activity, whether you finish, your own feedback, and the sensor "
            "window, kept separate from that feedback."
        )
    elif agreed:
        st.caption(
            "Consent applies to the id above. The sidebar source is the "
            "simulator, so a consented start is refused and nothing is "
            "logged. Choose Serial (ESP32) to read the wrist device."
        )
    with st.expander("Leave the pilot"):
        st.caption(
            "Withdraw deletes that id's sessions and raw files and keeps the "
            "id with consent recorded as withdrawn. Erase also removes the id."
        )
        leave_col, erase_col = st.columns(2)
        if leave_col.button("Withdraw this id"):
            _forget_id(service, student, erase=False)
        if erase_col.button("Erase this id"):
            _forget_id(service, student, erase=True)

    candidates = service.activities_for(need, available_time_seconds=minutes * 60)
    choice_labels = {"auto": "Let MindMitra choose for me"}
    for activity in candidates:
        choice_labels[activity.activity_id] = activity.name
    pick = st.selectbox(
        "Preferred activity (optional)",
        options=["auto", *[a.activity_id for a in candidates]],
        format_func=lambda key: choice_labels[key],
    )

    if st.button("Start session", type="primary"):
        preferences = () if pick == "auto" else (pick,)
        student_id = student.strip()
        if agreed and (not student_id or student_id == "student"):
            st.warning(
                "Choose a pseudonymous id for the pilot. "
                "The shared placeholder is refused."
            )
            return
        spinner = (
            "Reading the wrist device..."
            if uses_device
            else "Checking in and choosing an activity..."
        )
        with st.spinner(spinner):
            try:
                with _window(open_window) as source:
                    if agreed:
                        service.db.set_consent(student_id, "granted")
                        started = service.start_session(
                            student_id=student_id,
                            need=need,
                            available_time_seconds=minutes * 60,
                            preferences=preferences,
                            pre_scenario="normal",
                            seed=42,
                            consent_required=True,
                            source=source,
                        )
                    else:
                        started = service.start_session(
                            student_id=student_id or "student",
                            need=need,
                            available_time_seconds=minutes * 60,
                            preferences=preferences,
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
                st.warning(f"The wrist device did not produce a window: {exc}")
                if agreed:
                    st.caption("Consent is recorded as granted. No session was logged.")
                return
        if started.activity is None:
            st.warning("No activity matched that time. Try allowing a little longer.")
            return

        ss["guide_student"] = student.strip() or "student"
        ss["guide_device"] = source is not None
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

def _render_active(service: DashboardService, open_window) -> None:
    ss = st.session_state
    started: StartedSession = ss["guide_started"]
    activity = started.activity
    if activity is None:
        _reset()
        st.rerun()
        return

    st.markdown(f"### {activity.name}")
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

    if ss["guide_plan"].is_breathing:
        names = list(pattern_names())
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

    _render_player(
        _player_html(plan, int(GUIDED.get("countdown_seconds", 3))),
        height=_PLAYER_FALLBACK_HEIGHT,
    )

    done_col, cancel_col = st.columns([2, 1])
    if done_col.button("Finished - give feedback", type="primary"):
        ss["guide_completed"] = True
        ss["guide_stage"] = "feedback"
        st.rerun()
    if cancel_col.button("Cancel session"):
        _finish(
            service,
            open_window,
            completed=False,
            feedback=SubjectiveFeedback(),
            show=False,
        )
        _reset()
        st.rerun()


# ── stage: brief feedback ────────────────────────────────────────────

def _render_feedback(service: DashboardService, open_window) -> None:
    ss = st.session_state
    st.markdown("### How was that?")
    st.caption("Your own report is kept separate from the sensor readings.")

    helped_label = st.radio(
        "Did this help?", options=list(_HELPED_OPTIONS.keys()), horizontal=True
    )
    rating = st.slider("How do you feel now? (0 = low, 10 = good)", 0, 10, 6)
    notes = st.text_area("Anything you noticed (optional)")

    if st.button("Finish and log session", type="primary"):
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
            show=True,
        )
        st.session_state["guide_stage"] = "summary"
        st.rerun()


# ── stage: summary ───────────────────────────────────────────────────

def _render_summary() -> None:
    ss = st.session_state
    service = _service()
    result = ss.get("guide_result")

    st.success("Session logged. Thanks for checking in.")
    if result is not None:
        analysis = result.analysis
        col1, col2 = st.columns(2)
        with col1:
            st.metric(
                "Activity",
                result.started.activity.name if result.started.activity else "-",
            )
            st.metric("Duration", f"{analysis.duration_seconds or 0}s")
        with col2:
            subj = analysis.subjective_score
            st.metric("Your rating", "-" if subj is None else f"{subj * 100:.0f}%")
            if analysis.physiological.reliable:
                delta = analysis.physiological.hr_median_delta
                st.metric(
                    "Heart-rate change",
                    "-" if delta is None else f"{delta:+.1f} bpm",
                )
            else:
                st.metric("Sensor response", "not reliable")

        st.caption(
            "A sensor change is an observation, not proof the activity caused "
            "it. Your own report is what guides future suggestions."
        )

    st.caption("MindMitra will use this to adjust future recommendations.")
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


# ── internal helpers ─────────────────────────────────────────────────

def _finish(
    service: DashboardService,
    open_window,
    *,
    completed: bool,
    feedback: SubjectiveFeedback,
    show: bool,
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
        if show:
            st.warning(f"Session could not be logged: {type(exc).__name__}: {exc}")
        return
    if show:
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

def _player_html(plan, countdown_seconds: int) -> str:
    payload = {
        "name": plan.name,
        "is_breathing": plan.is_breathing,
        "cycles": plan.cycles,
        "total_seconds": plan.total_seconds,
        "countdown_seconds": countdown_seconds,
        "steps": [step.to_dict() for step in plan.steps],
    }
    data = json.dumps(payload).replace("</", "<\\/")
    return _PLAYER_TEMPLATE.replace("__PLAN__", data)


# NOTE: styles are scoped under ``.mm-guided`` and element ids are prefixed
# with ``mmg_`` so this fragment is safe to inline into the app document.
_PLAYER_TEMPLATE = r"""
<div class="mm-guided">
  <style>
    .mm-guided { background:#0e1117; color:#fafafa; border:1px solid rgba(255,255,255,0.12);
      border-radius:16px; padding:16px 16px 20px; text-align:center; box-sizing:border-box;
      font-family:-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; }
    .mm-guided .mmg-meta { font-size:12px; letter-spacing:.06em; text-transform:uppercase; color:#8b949e; }
    .mm-guided .mmg-stage { height:212px; display:flex; align-items:center; justify-content:center; }
    .mm-guided .mmg-ring { width:196px; height:196px; border-radius:50%; display:flex; align-items:center;
      justify-content:center; background:radial-gradient(circle, rgba(255,255,255,.06), rgba(255,255,255,0) 70%); }
    .mm-guided .mmg-circle { width:152px; height:152px; border-radius:50%; display:flex; align-items:center;
      justify-content:center; will-change:transform; box-shadow:0 0 46px rgba(76,139,245,.28);
      background:radial-gradient(circle at 30% 30%, #8ab6ff, #3f6fd1); transform:scale(.72); }
    .mm-guided .mmg-count { font-size:46px; font-weight:700; color:#fff; text-shadow:0 2px 8px rgba(0,0,0,.35); }
    .mm-guided .mmg-label { font-size:26px; font-weight:600; min-height:34px; }
    .mm-guided .mmg-label.mmg-small { font-size:18px; font-weight:500; color:#e6edf3; line-height:1.35; min-height:50px; }
    .mm-guided .mmg-hint { color:#9aa4b2; font-size:14px; margin-top:6px; min-height:20px; }
    .mm-guided .mmg-progress { height:8px; background:rgba(255,255,255,.10); border-radius:999px; overflow:hidden;
      margin:16px 4px; }
    .mm-guided .mmg-bar { height:100%; width:0%; border-radius:999px;
      background:linear-gradient(90deg,#3ba55d,#4c8bf5); transition:width .18s linear; }
    .mm-guided .mmg-start { background:#4c8bf5; color:#fff; border:0; border-radius:10px; padding:11px 22px;
      font-size:15px; font-weight:600; cursor:pointer; }
    .mm-guided .mmg-start:disabled { opacity:.55; cursor:default; }
  </style>
  <div class="mmg-meta" id="mmg_meta"></div>
  <div class="mmg-stage"><div class="mmg-ring"><div class="mmg-circle" id="mmg_circle"><div class="mmg-count" id="mmg_count">3</div></div></div></div>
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

  function setIdle() {
    label.classList.remove('mmg-small');
    label.textContent = 'Get ready';
    hint.textContent = 'Press start when you are ready.';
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
    if (s.kind === 'inhale') { hint.textContent = 'In through your nose'; setCircle(1.0, COLOR_IN, s.seconds); beep(523.25); }
    else if (s.kind === 'exhale') { hint.textContent = 'Out slowly'; setCircle(0.55, COLOR_OUT, s.seconds); beep(392); }
    else if (s.kind === 'hold') { hint.textContent = 'Hold gently'; circle.style.transition = 'none'; beep(440); }
    else { hint.textContent = 'Follow the instruction'; setCircle(0.72, COLOR_TASK, s.seconds); beep(330); }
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
        hint.textContent = 'Settle in and follow the circle.';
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
