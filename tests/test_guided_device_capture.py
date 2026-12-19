"""The guided session must borrow the serial port from the live reader."""

import sys

import pytest

from app.dashboard.guided_capture import (
    WindowSourceChanged,
    guided_device_window,
    require_same_source,
)
from app.sensors.capture import BleCapture, SerialCapture


class _Gate:
    def __init__(self) -> None:
        self.events: list[str] = []

    def pause(self) -> None:
        self.events.append("pause")

    def resume(self) -> None:
        self.events.append("resume")


def test_serial_choice_pauses_the_live_reader_and_yields_the_device():
    gate = _Gate()
    with guided_device_window("serial", port="COM6", baud_rate=115200, gate=gate) as source:
        assert isinstance(source, SerialCapture)
        assert source.port == "COM6"
        assert source.baud_rate == 115200
        assert gate.events == ["pause"]
    assert gate.events == ["pause", "resume"]


def test_ble_choice_pauses_the_live_reader_and_yields_wireless_capture():
    gate = _Gate()
    with guided_device_window("ble", port="COM6", baud_rate=115200, gate=gate) as source:
        assert isinstance(source, BleCapture)
        assert gate.events == ["pause"]
    assert gate.events == ["pause", "resume"]


def test_simulator_choice_does_not_pause_the_live_reader():
    gate = _Gate()
    with guided_device_window(
        "simulated:mixed", port="COM6", baud_rate=115200, gate=gate
    ) as source:
        assert source is None
    assert gate.events == []


def test_serial_window_resumes_the_reader_when_capture_fails():
    gate = _Gate()
    with pytest.raises(RuntimeError):
        with guided_device_window("serial", port="COM6", baud_rate=115200, gate=gate):
            raise RuntimeError("port busy")
    assert gate.events == ["pause", "resume"]


def test_post_window_must_use_the_same_source_as_the_pre_window():
    device = SerialCapture("COM6")
    assert require_same_source(True, device) is device
    assert require_same_source(False, None) is None
    with pytest.raises(WindowSourceChanged):
        require_same_source(True, None)
    with pytest.raises(WindowSourceChanged):
        require_same_source(False, device)


@pytest.fixture
def _without_leaving_streamlit_imported():
    """Importing the dashboard script loads Streamlit. Drop it afterward.

    Other tests assert that importing a UI-free module leaves Streamlit out
    of ``sys.modules``. Those checks share this process, so this fixture
    removes Streamlit once the live-reader test is done.
    """
    yield
    for name in list(sys.modules):
        if name == "streamlit" or name.startswith("streamlit."):
            del sys.modules[name]


def _simulated_reader():
    from app.dashboard.app import _LiveReader

    return _LiveReader(
        "COM6",
        115200,
        source_kind="simulated",
        sim_mode="sitting",
        sim_rate=25,
        sim_seed=1,
    )


def test_pause_stops_the_live_reader_until_resume(_without_leaving_streamlit_imported):
    from app.dashboard.app import _LiveReaderPool

    pool = _LiveReaderPool("COM6", 115200)
    key = ("simulated", "sitting", 25, 1)
    reader = pool.get(key, _simulated_reader)
    assert reader._thread.is_alive()

    pool.pause()
    assert not reader._thread.is_alive()
    held = pool.get(key, _simulated_reader)
    assert not held._thread.is_alive()

    pool.resume()
    restarted = pool.get(key, _simulated_reader)
    assert restarted._thread.is_alive()
    pool.pause()
