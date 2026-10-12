"""MindMitra local dashboard (Streamlit entry point).

A lightweight laptop UI for the closed-loop workflow: select a need, capture
a pre-activity window, receive an explainable recommendation, run the guided
activity, capture a post-activity window, give feedback, and see the response
analysis and personalization update.  History is read back from the local
SQLite database.

Run from the repository root::

    streamlit run app/dashboard/app.py
    # or
    python -m app.dashboard

All capture uses the simulator so the loop works without hardware; the
scenario for each window is selectable.  MindMitra is a wellbeing-support
prototype, not a medical device (docs/SAFETY_PRIVACY.md).
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import streamlit as st

from app.config import (
    DATABASE_PATH,
    DEFAULT_NEED,
    NEEDS,
    PROJECT_NAME,
    VERSION,
)
from app.dashboard.service import (
    DEFAULT_SAMPLING_RATE_HZ,
    DEFAULT_WINDOW_SECONDS,
    DashboardService,
)
from app.database import Database
from app.response import SubjectiveFeedback
from app.sensors.simulator import SensorSimulator

_SCENARIOS = list(SensorSimulator.VALID_SCENARIOS)
_NEED_LABELS = {need: meta.get("label", need) for need, meta in NEEDS.items()}


def _fmt(value, unit="", digits=2) -> str:
    if value is None:
        return "not available"
    return f"{value:.{digits}f}{(' ' + unit) if unit else ''}"


def _render_pre_window(window) -> None:
    col1, col2, col3 = st.columns(3)
    col1.metric("Heart rate (median)", _fmt(window.heart_rate.median_bpm.value, "BPM", 1))
    col2.metric("GSR (median)", _fmt(window.gsr.median_adc.value, "ADC counts", 0))
    col3.metric("Samples", window.meta.n_total)
    if window.quality.movement_contaminated:
        st.warning("Movement was detected in this window; sensor readings are limited.")


def _render_response(completed) -> None:
    analysis = completed.analysis
    st.subheader("How the activity was received")
    st.caption(
        "Subjective feedback and physiological change are kept separate. A "
        "physiological change is an observation, not proof that the activity "
        "caused any improvement."
    )

    left, right = st.columns(2)
    with left:
        st.markdown("**Your feedback (subjective)**")
        helped = analysis.subjective.helped
        helped_text = (
            "Yes" if helped is True else "No" if helped is False else "Not given"
        )
        st.write(f"Helped: {helped_text}")
        st.write(f"Rating: {_fmt(analysis.subjective.rating, '', 2)}")
        st.write(f"Subjective score: {_fmt(analysis.subjective_score, '', 2)}")
    with right:
        st.markdown("**Sensor change (physiological, descriptive)**")
        phys = analysis.physiological
        st.write(f"Reliable comparison: {'yes' if phys.reliable else 'no'}")
        st.write(f"HR change: {_fmt(phys.hr_median_delta, 'BPM', 1)}")
        st.write(f"GSR relative change: {_fmt(phys.gsr_relative_change_delta, '', 3)}")
        st.write(f"Accel change: {_fmt(phys.accel_magnitude_mean_delta, 'm/s^2', 2)}")
        if not phys.reliable:
            st.info(
                "A reliable physiological comparison is not available for this "
                "session; missing or poor-quality measurements are shown as "
                "'not available' rather than zero."
            )

    if analysis.flags:
        st.caption("Flags: " + ", ".join(analysis.flags))

    score = completed.personalization_score
    if score is None:
        st.write(
            "Personalization: not enough history yet; recommendations still use "
            "the rule-based engine."
        )
    else:
        st.write(f"Updated personalization score for this activity/need: {score:.2f}")


def _history_section(service: DashboardService, student_id: str) -> None:
    with st.expander("Session history (local database)"):
        rows = service.history(student_id)
        if not rows:
            st.write("No sessions recorded yet.")
            return
        for row in rows:
            helped = row["subjective_helped"]
            helped_text = "yes" if helped == 1 else "no" if helped == 0 else "-"
            st.write(
                f"- **{row['activity_id']}** for *{row['need']}* "
                f"({row['created_at']}) - completed: "
                f"{'yes' if row['completed'] else 'no'}, helped: {helped_text}, "
                f"physiological reliable: "
                f"{'yes' if row['physiological_reliable'] else 'no'}"
            )


def _run_guided_timer(seconds: int) -> None:
    placeholder = st.empty()
    progress = st.progress(0.0)
    for elapsed in range(int(seconds)):
        placeholder.metric("Guided activity", f"{int(seconds) - elapsed} s remaining")
        progress.progress(min(1.0, elapsed / max(seconds, 1)))
        time.sleep(1)
    placeholder.success("Time is up.")
    progress.progress(1.0)


def main() -> None:
    st.set_page_config(page_title=PROJECT_NAME, layout="wide")
    st.title(f"{PROJECT_NAME} v{VERSION} - Local Dashboard")
    st.caption(
        "Wellbeing-support prototype. MindMitra does not detect or classify "
        "stress or any mental-health condition; you choose what you need."
    )

    os.makedirs(os.path.dirname(os.path.abspath(DATABASE_PATH)) or ".", exist_ok=True)
    db = Database(DATABASE_PATH)
    service = DashboardService(db)

    with st.sidebar:
        st.header("Session setup")
        student_id = st.text_input("Student id (anonymous)", value="demo-student")
        need = st.selectbox(
            "What do you need?",
            options=list(NEEDS.keys()),
            index=list(NEEDS.keys()).index(DEFAULT_NEED),
            format_func=lambda key: _NEED_LABELS.get(key, key),
        )
        available_minutes = st.number_input(
            "Available time (minutes)", min_value=1, max_value=30, value=5
        )
        st.subheader("Simulated capture")
        pre_scenario = st.selectbox("Pre-activity scenario", _SCENARIOS, index=2)
        post_scenario = st.selectbox("Post-activity scenario", _SCENARIOS, index=3)
        window_seconds = st.number_input(
            "Window length (seconds)", min_value=1.0, max_value=60.0,
            value=DEFAULT_WINDOW_SECONDS, step=1.0,
        )
        sampling_rate_hz = st.number_input(
            "Sampling rate (Hz)", min_value=5, max_value=100,
            value=DEFAULT_SAMPLING_RATE_HZ, step=5,
        )
        seed = st.number_input("Simulation seed", min_value=0, value=42, step=1)
        st.caption("Scenario readings are software test signals, not physiology.")

    if "phase" not in st.session_state:
        st.session_state.phase = "idle"
        st.session_state.started = None
        st.session_state.completed = None

    capture_kwargs = dict(
        window_seconds=float(window_seconds),
        sampling_rate_hz=int(sampling_rate_hz),
        seed=int(seed),
    )
    available_time_seconds = int(available_minutes) * 60

    try:
        if st.session_state.phase == "idle":
            st.subheader("Start a session")
            st.write(
                "Select your need and time on the left, then capture a short "
                "pre-activity window and receive a recommendation."
            )
            if st.button("Start session", type="primary"):
                st.session_state.started = service.start_session(
                    student_id=student_id,
                    need=need,
                    available_time_seconds=available_time_seconds,
                    pre_scenario=pre_scenario,
                    **capture_kwargs,
                )
                st.session_state.completed = None
                st.session_state.phase = "active"
                st.rerun()

        elif st.session_state.phase == "active":
            started = st.session_state.started
            rec = started.recommendation
            st.subheader("Your recommended activity")
            if started.quality_status != "good":
                st.warning(
                    "Sensor quality in the pre-activity window was limited; this "
                    "recommendation is based on your selected need, not on sensor "
                    "readings."
                )
            if rec.recommended is not None:
                item = rec.recommended
                st.markdown(f"### {item.name}")
                st.write(f"Reason: {item.reason}")
                st.write(
                    f"Suggested duration: "
                    f"{item.duration_seconds // 60} min "
                    f"{item.duration_seconds % 60} s"
                )
                if started.activity is not None:
                    st.write(f"Guidance: {started.activity.instructions}")
                    if started.activity.safety_notes:
                        st.info(f"Safety: {started.activity.safety_notes}")
                    if started.activity.accessibility:
                        st.caption(f"Accessibility: {started.activity.accessibility}")
            else:
                st.warning("No activity fits the selected need and time.")

            with st.expander("Alternatives"):
                for alt in rec.alternatives:
                    st.write(f"- {alt.name} ({alt.duration_seconds}s) - {alt.reason}")

            st.divider()
            st.markdown("**Pre-activity window**")
            _render_pre_window(started.pre_window)

            st.divider()
            default_seconds = min(max(started.suggested_duration_seconds(), 1), 30)
            timer_seconds = st.number_input(
                "Guided timer length (seconds)",
                min_value=1, max_value=900, value=int(default_seconds),
                help="Shortened for quick demos; activities are typically 1-10 minutes.",
            )
            col_a, col_b = st.columns(2)
            if col_a.button("Run guided timer", type="primary"):
                _run_guided_timer(int(timer_seconds))
                st.session_state.phase = "feedback"
                st.rerun()
            if col_b.button("Skip to feedback"):
                st.session_state.phase = "feedback"
                st.rerun()

        elif st.session_state.phase == "feedback":
            started = st.session_state.started
            st.subheader("How did it go?")
            with st.form("feedback_form"):
                helped_choice = st.radio(
                    "Did the activity help?", ["Yes", "No", "Not sure"], index=0
                )
                add_rating = st.checkbox("Add a rating (0 = not at all, 1 = very much)")
                rating = st.slider("Rating", 0.0, 1.0, 0.5, 0.05)
                notes = st.text_area("Notes (optional)", value="")
                completed = st.checkbox("I completed the activity", value=True)
                submitted = st.form_submit_button("Save results", type="primary")

            if submitted:
                helped = {"Yes": True, "No": False, "Not sure": None}[helped_choice]
                feedback = SubjectiveFeedback(
                    helped=helped,
                    rating=float(rating) if add_rating else None,
                    notes=notes.strip(),
                )
                st.session_state.completed = service.finish_session(
                    started,
                    post_scenario=post_scenario,
                    feedback=feedback,
                    completed=completed,
                    duration_seconds=started.suggested_duration_seconds() or None,
                    **capture_kwargs,
                )
                st.session_state.phase = "done"
                st.rerun()

        elif st.session_state.phase == "done":
            completed = st.session_state.completed
            st.success("Session saved.")
            st.markdown(f"**Activity:** {completed.activity_id} (for {completed.need})")
            _render_response(completed)
            if st.button("Start another session"):
                st.session_state.phase = "idle"
                st.session_state.started = None
                st.session_state.completed = None
                st.rerun()

        _history_section(service, student_id)
    finally:
        db.close()


if __name__ == "__main__":
    main()
