"""Landing on the session picker from a high-reading suggestion.

The dashboard's "Start a ... session" button calls jump_to_activity so
the picker arrives with the feeling, the time and the suggested activity
already chosen.
"""

import sys

import pytest
import streamlit as st

from app.dashboard import guided_ui
from app.dashboard.guided_ui import jump_to_activity


@pytest.fixture(autouse=True)
def _without_leaving_streamlit_imported():
    """Drop Streamlit after each test.

    Other tests assert that importing a UI-free module leaves Streamlit
    out of ``sys.modules``. Those checks share this process, so this
    fixture removes Streamlit once these state tests are done - the same
    deal test_guided_device_capture makes.
    """
    yield
    for name in list(sys.modules):
        if name == "streamlit" or name.startswith("streamlit."):
            del sys.modules[name]


def test_jump_to_activity_preselects_the_suggested_session():
    st.session_state["guide_stage"] = "active"
    jump_to_activity("box_breathing")
    assert st.session_state["guide_stage"] == "select"
    assert st.session_state["guide_feeling"] == "stressed"
    assert st.session_state["guide_minutes"] == 3
    assert st.session_state["guide_activity_pick"] == "box_breathing"


def test_jump_to_activity_leaves_a_running_session_first():
    st.session_state["guide_stage"] = "feedback"
    st.session_state["guide_started"] = object()
    st.session_state["guide_completed"] = False
    jump_to_activity("box_breathing")
    assert st.session_state["guide_stage"] == "select"
    assert st.session_state["guide_started"] is None
    assert st.session_state["guide_completed"] is True


def test_jump_to_activity_falls_back_when_the_activity_is_unknown():
    jump_to_activity("not_an_activity", minutes=20)
    assert st.session_state["guide_feeling"] == "stressed"
    assert st.session_state["guide_activity_pick"] == "auto"
    assert st.session_state["guide_minutes"] == 15


def test_jump_to_activity_picks_a_feeling_that_shows_the_activity():
    # The low-heart-rate suggestion sits under tiredness, not the
    # default feeling's relaxation need, so the feeling has to move.
    jump_to_activity("seated_energizer")
    assert st.session_state["guide_feeling"] == "tired"
    assert st.session_state["guide_activity_pick"] == "seated_energizer"


def test_jump_to_activity_clamps_time_to_the_slider_range():
    jump_to_activity("box_breathing", minutes=0)
    assert st.session_state["guide_minutes"] == 1


class _FakeService:
    def __init__(self, counts):
        self.db = _FakeDb(counts)


class _FakeDb:
    def __init__(self, counts):
        self._counts = counts

    def activity_use_counts(self, student_id):
        return dict(self._counts)


def test_activity_counts_adds_saved_responses_to_this_run(monkeypatch):
    monkeypatch.setattr(
        guided_ui, "_service", lambda: _FakeService({"box_breathing": 2})
    )
    st.session_state["activity_counts"] = {"box_breathing": 1, "eye_rest": 3}
    assert guided_ui.activity_counts("s-1") == {"box_breathing": 3, "eye_rest": 3}


def test_activity_counts_survives_a_database_that_cannot_be_read(monkeypatch):
    def _boom():
        raise RuntimeError("no database")

    monkeypatch.setattr(guided_ui, "_service", _boom)
    st.session_state["activity_counts"] = {"eye_rest": 2}
    assert guided_ui.activity_counts("s-1") == {"eye_rest": 2}

    st.session_state["activity_counts"] = None
    assert guided_ui.activity_counts("s-1") == {}


def test_activity_counts_defaults_to_the_placeholder_student(monkeypatch):
    seen = []

    class _RecordingService:
        class db:
            @staticmethod
            def activity_use_counts(student_id):
                seen.append(student_id)
                return {}

    monkeypatch.setattr(guided_ui, "_service", lambda: _RecordingService)
    st.session_state.pop("guide_student", None)
    st.session_state["activity_counts"] = None
    assert guided_ui.activity_counts() == {}
    assert seen == ["student"]


def test_note_activity_started_counts_a_demo_session():
    st.session_state["activity_counts"] = {"box_breathing": 1}
    guided_ui._note_activity_started("eye_rest")
    guided_ui._note_activity_started("eye_rest")
    assert st.session_state["activity_counts"] == {"box_breathing": 1, "eye_rest": 2}


def test_note_activity_started_ignores_a_missing_activity():
    st.session_state["activity_counts"] = {"eye_rest": 1}
    guided_ui._note_activity_started("")
    assert st.session_state["activity_counts"] == {"eye_rest": 1}
