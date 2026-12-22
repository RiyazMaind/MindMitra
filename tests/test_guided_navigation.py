"""Landing on the session picker from a high-reading suggestion.

The dashboard's "Start a ... session" button calls jump_to_activity so
the picker arrives with the feeling, the time and the suggested activity
already chosen.
"""

import sys

import pytest
import streamlit as st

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
