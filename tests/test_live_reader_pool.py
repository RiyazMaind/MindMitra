"""The live dashboard reader is shared across browser sessions.

A second tab must keep reading the current reader, and a newly opened
tab must not reset a running wearable stream back to the simulator.
"""

import sys

import pytest


@pytest.fixture
def _without_leaving_streamlit_imported():
    """Importing the dashboard script loads Streamlit. Drop it afterward."""
    yield
    for name in list(sys.modules):
        if name == "streamlit" or name.startswith("streamlit."):
            del sys.modules[name]


def _reader(mode: str):
    from app.dashboard.app import _LiveReader

    return _LiveReader(
        "COM6",
        115200,
        source_kind="simulated",
        sim_mode=mode,
        sim_rate=25,
        sim_seed=1,
    )


def test_current_reader_follows_the_pool_after_the_source_changes(
    _without_leaving_streamlit_imported,
):
    from app.dashboard.app import _LiveReaderPool

    pool = _LiveReaderPool("COM6", 115200)
    first = pool.get(("simulated", "sitting", 25, 1), lambda: _reader("sitting"))
    second = pool.get(("simulated", "mixed", 25, 1), lambda: _reader("mixed"))

    assert second is not first
    assert pool.current() is second
    assert pool.active_kind() == "simulated"
    pool.pause()


def test_new_session_defaults_to_the_running_wireless_source(
    _without_leaving_streamlit_imported,
):
    from app.dashboard.app import _sidebar_source_index

    assert _sidebar_source_index("ble") == 1
    assert _sidebar_source_index("serial") == 2
    assert _sidebar_source_index("simulated") == 0
    assert _sidebar_source_index(None) == 0
