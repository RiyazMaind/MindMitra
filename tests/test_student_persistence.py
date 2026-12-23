"""The chosen student id must survive a session.

The picker's id controls are unmounted while a session runs, and
``_reset()`` is called on the way back to the picker. Neither may change
who the student is: the id only changes when the student changes it.
The same id is what the page reports at the top and what the coverage
caption counts, so a control that comes back blank has to be refilled
rather than fall back to the shared placeholder. The caption and the
automatic pick also have to move together: an activity already tried is
left out of the automatic choice so the count can climb.
"""

import sys

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from app.dashboard.guided_ui import _reset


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


class _FakeDb:
    def __init__(self, saved=()):
        self._saved = list(saved)

    def list_student_ids(self):
        return list(self._saved)

    def activity_use_counts(self, student_id):
        return {}

    def set_consent(self, student_id, status):
        return None

    def withdraw_student(self, student_id, **kwargs):
        return None


class _FakeService:
    def __init__(self, saved=(), activities=()):
        self.db = _FakeDb(saved)
        self._activities = tuple(activities)

    def activities_for(self, need, *, available_time_seconds=None):
        return self._activities

    def export_student_csv(self, student_id):
        raise RuntimeError("no export in this test")

    def reset_student_history(self, student_id, **kwargs):
        return None

    def student_report(self, student_id):
        return None


def _script():
    from app.dashboard import guided_ui

    # Drop the id controls from the state the way a widget that stopped
    # rendering does, so the picker has to rebuild them from the id the
    # last session used. Deleting them from outside the run is refused
    # for widget keys, so the test sets this flag instead. The state is
    # read through guided_ui rather than by importing Streamlit here:
    # an earlier test in this file has already dropped Streamlit from
    # ``sys.modules``, and re-importing it would give this script a
    # second, incompatible copy.
    if guided_ui.st.session_state.pop("_wipe_id_controls", False):
        for key in ("guide_id_choice", "guide_new_id", "guide_saved_id"):
            guided_ui.st.session_state.pop(key, None)

    guided_ui.render_guided_session()


def _restore_streamlit():
    """Put Streamlit back into ``sys.modules`` before running a script.

    The autouse fixtures in this test package drop Streamlit after each
    test so the UI-free purity checks stay honest. Re-importing it later
    would hand the fragment machinery a second copy of the module, and a
    second ``ContextVar`` to read the thread state from - rendering a
    fragment would then fail with "FragmentThreadState not initialized".
    The copy this file imported at collection time is still alive, so it
    is put back instead.
    """
    import types

    stack = [st]
    sys.modules["streamlit"] = st
    while stack:
        module = stack.pop()
        for value in vars(module).values():
            if not isinstance(value, types.ModuleType):
                continue
            if not value.__name__.startswith("streamlit."):
                continue
            if sys.modules.get(value.__name__) is not value:
                sys.modules[value.__name__] = value
                stack.append(value)


def _run(at):
    _restore_streamlit()
    at.run()
    assert not at.exception, at.exception
    return at


def test_reset_keeps_the_chosen_student():
    st.session_state["guide_student"] = "alice"
    _reset()
    assert st.session_state["guide_student"] == "alice"


def test_reset_keeps_the_student_after_the_history_is_cleared():
    st.session_state["guide_student"] = "alice"
    st.session_state["guide_stage"] = "summary"
    _reset()
    assert st.session_state["guide_student"] == "alice"
    assert st.session_state["guide_stage"] == "select"


def test_typed_student_id_survives_leaving_the_picker(monkeypatch):
    monkeypatch.setattr(
        "app.dashboard.guided_ui._service", lambda: _FakeService()
    )

    at = _run(AppTest.from_function(_script, default_timeout=60))
    at.radio(key="guide_id_choice").set_value("new")
    _run(at)
    at.text_input(key="guide_new_id").set_value("alice")
    _run(at)
    assert at.text_input(key="guide_new_id").value == "alice"

    # A stage with no id controls on screen (the summary after a session).
    at.session_state["guide_stage"] = "summary"
    _run(at)

    at.session_state["guide_stage"] = "select"
    _run(at)
    assert at.text_input(key="guide_new_id").value == "alice"


def test_id_choice_survives_leaving_the_picker(monkeypatch):
    monkeypatch.setattr(
        "app.dashboard.guided_ui._service", lambda: _FakeService()
    )

    at = _run(AppTest.from_function(_script, default_timeout=60))
    # "existing" is not the default here (there are no saved ids yet), so
    # it can only still be showing if the choice itself survived.
    at.radio(key="guide_id_choice").set_value("existing")
    _run(at)

    at.session_state["guide_stage"] = "summary"
    _run(at)

    at.session_state["guide_stage"] = "select"
    _run(at)
    assert at.radio(key="guide_id_choice").value == "existing"


def test_a_lost_new_id_control_refills_from_the_last_student(monkeypatch):
    monkeypatch.setattr(
        "app.dashboard.guided_ui._service", lambda: _FakeService()
    )

    at = _run(AppTest.from_function(_script, default_timeout=60))
    at.session_state["guide_student"] = "alice"
    # The control comes back without a value (a pruned widget), which
    # must not drop back to the shared placeholder.
    at.session_state["_wipe_id_controls"] = True
    _run(at)

    assert at.radio(key="guide_id_choice").value == "new"
    assert at.text_input(key="guide_new_id").value == "alice"


def test_a_lost_saved_id_control_refills_from_the_last_student(monkeypatch):
    monkeypatch.setattr(
        "app.dashboard.guided_ui._service",
        lambda: _FakeService(saved=["alice", "bob"]),
    )

    at = _run(AppTest.from_function(_script, default_timeout=60))
    # Saved ids exist, so the picker opens on them rather than on a
    # brand new student.
    assert at.radio(key="guide_id_choice").value == "existing"

    at.session_state["guide_student"] = "bob"
    at.session_state["_wipe_id_controls"] = True
    _run(at)

    assert at.radio(key="guide_id_choice").value == "existing"
    assert at.selectbox(key="guide_saved_id").value == "bob"


def test_the_page_reports_whatever_id_the_picker_is_using():
    from app.dashboard.guided_ui import current_user

    for key in ("guide_id_choice", "guide_new_id", "guide_saved_id", "guide_student"):
        st.session_state.pop(key, None)
    assert current_user() == "student"

    # Nothing typed yet: the page still shows the id the last session used.
    st.session_state["guide_student"] = "testnew"
    assert current_user() == "testnew"

    st.session_state["guide_id_choice"] = "new"
    st.session_state["guide_new_id"] = "kiran"
    assert current_user() == "kiran"

    st.session_state["guide_new_id"] = "   "
    assert current_user() == "testnew"

    st.session_state["guide_id_choice"] = "existing"
    st.session_state["guide_saved_id"] = "anu"
    assert current_user() == "anu"


def _relaxation_activities():
    from app.activities import default_catalog

    return default_catalog().for_need("relaxation", available_time_seconds=180)


def test_the_caption_points_at_another_feeling_once_this_one_is_used_up(monkeypatch):
    activities = _relaxation_activities()
    monkeypatch.setattr(
        "app.dashboard.guided_ui._service",
        lambda: _FakeService(activities=activities),
    )

    at = _run(AppTest.from_function(_script, default_timeout=60))
    at.session_state["activity_counts"] = {a.activity_id: 1 for a in activities}
    _run(at)

    captions = [c.value for c in at.caption]
    assert any("Try each one at least once" in c for c in captions)
    assert any("Pick a different feeling" in c for c in captions)


def test_the_caption_stays_quiet_while_activities_are_left_to_try(monkeypatch):
    activities = _relaxation_activities()
    monkeypatch.setattr(
        "app.dashboard.guided_ui._service",
        lambda: _FakeService(activities=activities),
    )

    at = _run(AppTest.from_function(_script, default_timeout=60))
    at.session_state["activity_counts"] = {activities[0].activity_id: 1}
    _run(at)

    captions = [c.value for c in at.caption]
    assert any("Try each one at least once" in c for c in captions)
    assert not any("Pick a different feeling" in c for c in captions)


def test_letting_mindmitra_choose_leaves_out_activities_already_tried(
    tmp_path, monkeypatch
):
    """The automatic pick has to move the coverage count along.

    Repeating the first activity every time is what leaves the caption
    stuck, so the picker passes the already-tried ids to the service as
    exclusions while an untried one still fits the feeling and the time.
    """
    from app.dashboard import guided_ui

    monkeypatch.setenv("MINDMITRA_DB", str(tmp_path / "mindmitra.db"))
    real_service = guided_ui._service
    seen: list = []
    holder: list = []

    class _Spy:
        def __init__(self, inner):
            self._inner = inner
            self.db = inner.db

        def activities_for(self, need, *, available_time_seconds=None):
            return self._inner.activities_for(
                need, available_time_seconds=available_time_seconds
            )

        def start_session(self, **kwargs):
            seen.append(tuple(kwargs.get("exclude") or ()))
            return self._inner.start_session(**kwargs)

        def __getattr__(self, name):
            return getattr(self._inner, name)

    def _factory():
        if not holder:
            holder.append(_Spy(real_service()))
        return holder[0]

    monkeypatch.setattr(guided_ui, "_service", _factory)

    candidates = _factory().activities_for("relaxation", available_time_seconds=180)
    assert candidates, "the picker needs at least one fitting activity"
    tried = [activity.activity_id for activity in candidates[:2]]

    at = _run(AppTest.from_function(_script, default_timeout=90))
    at.session_state["activity_counts"] = {activity_id: 1 for activity_id in tried}
    at.session_state["guide_activity_pick"] = "auto"
    _run(at)

    start = next(b for b in at.button if b.label == "Start session")
    start.click()
    _run(at)

    assert seen, "the picker never asked for an activity"
    assert seen[0] == tuple(tried)
    assert len(seen[0]) < len(candidates)
