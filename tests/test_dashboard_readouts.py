"""Heart-rate and steps dashboard readouts.

The live page shows these instead of a raw BPM column and a lone step
count. A firmware BPM of 0 means "no beat", so it must never appear as
the displayed heart rate.
"""

import re
from types import SimpleNamespace

import pytest

from app.dashboard.readouts import (
    heart_rate_readout,
    render_dashboards,
    render_trend_graphs,
    steps_readout,
    ten_second_trends,
)
from app.processing.movement import DataStatus, MovementState


def _activity(**overrides):
    base = dict(
        steps=12,
        moving=False,
        last_movement_seconds_ago=4.0,
        sedentary_seconds=1350.0,
        warn_seconds=2700.0,
        samples=100,
        movement_state=MovementState.LOW_MOVEMENT,
        data_status=DataStatus.OK,
        window=None,
        reminder_fired=False,
        interval_id=0,
        posture_confirmed=False,
        steps_last_minute=3,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def test_latest_valid_bpm_ignores_zero_blank_and_out_of_range():
    rows = [
        {"time_ms": 1000, "bpm": 70},
        {"time_ms": 2000, "bpm": 0},
        {"time_ms": 3000, "bpm": ""},
        {"time_ms": 4000, "bpm": None},
        {"time_ms": 5000, "bpm": 500},
        {"time_ms": 6000, "bpm": 74.2},
    ]
    view = heart_rate_readout(rows)
    assert view.current_bpm == 74.2
    assert view.min_bpm == 70
    assert view.max_bpm == 74.2
    assert view.valid_count == 2
    assert view.sample_count == 6
    assert view.series == ((1000, 70.0), (6000, 74.2))
    assert view.coverage == 2 / 6


def test_no_valid_beat_has_no_current_bpm():
    view = heart_rate_readout(
        [{"time_ms": 1, "bpm": 0}, {"time_ms": 2, "bpm": ""}]
    )
    assert view.current_bpm is None
    assert view.series == ()
    assert view.coverage == 0.0


def test_empty_heart_window_has_no_coverage():
    view = heart_rate_readout([])
    assert view.sample_count == 0
    assert view.coverage is None


def test_steps_readout_progress_and_labels():
    view = steps_readout(_activity())
    assert view.steps == 12
    assert view.steps_last_minute == 3
    assert view.movement_label == "Low movement"
    assert view.session_label == "22m 30s"
    assert view.progress == 0.5
    assert view.sensor_label == "Live"
    assert view.sensor_ok is True
    assert view.reminder is False


def test_steps_readout_pauses_progress_when_sensor_is_not_live():
    view = steps_readout(
        _activity(
            data_status=DataStatus.STALE,
            sedentary_seconds=None,
            movement_state=MovementState.UNKNOWN,
        )
    )
    assert view.progress is None
    assert view.session_label == "—"
    assert view.sensor_ok is False
    assert view.movement_label == "Assessing"


def test_dashboard_html_shows_bpm_and_hides_a_zero_heart_rate():
    heart = heart_rate_readout(
        [
            {"time_ms": 1000, "bpm": 68},
            {"time_ms": 2000, "bpm": 72},
            {"time_ms": 3000, "bpm": 0},
        ]
    )
    html = render_dashboards(heart, steps_readout(_activity(steps=128, steps_last_minute=4)))
    assert "Heart rate" in html
    assert "Steps" in html
    assert ">72<" in html
    assert ">128<" in html
    assert "4 in the last minute" in html
    assert html.count('class="mm-bar"') >= 2
    assert ">0<" not in html
    assert "not a medical" in html.lower() or "Unvalidated" in html


def test_timer_copy_distinguishes_assessing_from_paused():
    heart = heart_rate_readout(
        [{"time_ms": 1, "bpm": 70}, {"time_ms": 2, "bpm": 71}]
    )
    assessing = render_dashboards(
        heart,
        steps_readout(
            _activity(
                sedentary_seconds=None,
                movement_state=MovementState.UNKNOWN,
            )
        ),
    )
    paused = render_dashboards(
        heart,
        steps_readout(
            _activity(
                data_status=DataStatus.STALE,
                sedentary_seconds=None,
                movement_state=MovementState.UNKNOWN,
            )
        ),
    )
    assert "once movement is assessed" in assessing
    assert "paused" not in assessing
    assert "timer is paused" in paused


def test_ten_second_averages_ignore_a_zero_heart_rate():
    samples = [
        {"t": 1.0, "bpm": 70, "gsr": 100, "step": 0},
        {"t": 2.0, "bpm": 0, "gsr": 200, "step": 0},
        {"t": 3.0, "bpm": 80, "gsr": 300, "step": 1},
        {"t": 12.0, "bpm": 90, "gsr": 400, "step": 1},
    ]
    view = ten_second_trends(samples, now=15.0, history=20.0)
    assert [point.bpm for point in view.points] == [None, 75.0]
    assert [point.gsr for point in view.points] == [None, 200.0]
    assert [point.steps for point in view.points] == [None, 1]
    # The 90 bpm sample is still in the open block, so the screen holds
    # the average of the finished 10 seconds.
    assert view.bpm == 75.0
    assert view.gsr == 200.0
    assert view.steps == 1


def test_ten_second_gap_is_not_a_zero_reading():
    samples = [{"t": 1.0, "bpm": 60, "gsr": 5, "step": 0}]
    view = ten_second_trends(samples, now=25.0, history=20.0)
    assert view.points[0].bpm == 60.0
    assert view.points[0].steps == 0
    assert view.points[1].bpm is None
    assert view.points[1].gsr is None
    assert view.points[1].steps is None
    # The newest finished block is empty, so the number is blank.
    assert view.bpm is None
    assert view.steps is None


def test_an_open_window_does_not_change_the_finished_average():
    samples = [
        {"t": 1.0, "bpm": 60, "gsr": 200, "step": 0},
        {"t": 2.0, "bpm": 62, "gsr": 210, "step": 0},
        {"t": 3.0, "bpm": 61, "gsr": 205, "step": 0},
        {"t": 4.0, "bpm": 140, "gsr": 900, "step": 0},
        {"t": 11.0, "bpm": 200, "gsr": 1, "step": 0},
    ]
    view = ten_second_trends(samples, now=15.0, history=10.0)
    assert view.bpm == pytest.approx((60 + 62 + 61 + 140) / 4)
    assert view.gsr == pytest.approx((200 + 210 + 205 + 900) / 4)


def test_small_changes_stay_small_on_the_graph():
    samples = [
        {"t": 5.0, "bpm": 70, "gsr": 400, "step": 0},
        {"t": 15.0, "bpm": 74, "gsr": 430, "step": 0},
    ]
    html = render_trend_graphs(ten_second_trends(samples, now=20.0, history=20.0))
    heart = html.split("GSR")[0]
    heights = [int(match) for match in re.findall(r"height:(\d+)%", heart)]
    assert len(heights) >= 2
    assert max(heights) - min(heights) <= 20


def test_trend_graphs_show_bpm_gsr_and_steps_without_a_table():
    samples = [
        {"t": 1.0, "bpm": 70, "gsr": 400, "step": 0},
        {"t": 2.0, "bpm": 80, "gsr": 500, "step": 2},
    ]
    html = render_trend_graphs(ten_second_trends(samples, now=10.0, history=10.0))
    assert "Heart rate" in html
    assert "GSR" in html
    assert "Steps" in html
    assert "10-second" in html
    assert "<table" not in html
    assert html.count('class="mm-bar"') >= 1
    assert ">75<" in html
    assert ">450<" in html
    assert ">2<" in html


def test_screen_holds_the_finished_10_second_average():
    samples = [
        {"t": 1.0, "bpm": 80, "gsr": 400, "step": 1, "ir": 120_000},
        {"t": 6.0, "bpm": 60, "gsr": 200, "step": 1, "ir": 120_000},
        {"t": 12.0, "bpm": 100, "gsr": 900, "step": 4, "ir": 120_000},
    ]
    held = ten_second_trends(samples, now=15.0, history=20.0)
    assert held.bpm == 70.0
    assert held.gsr == 300.0
    assert held.steps == 2
    still = ten_second_trends(samples, now=19.0, history=20.0)
    assert still.bpm == 70.0
    assert still.gsr == 300.0
    assert still.steps == 2
    rolled = ten_second_trends(samples, now=20.0, history=20.0)
    assert rolled.bpm == 100.0
    assert rolled.gsr == 900.0
    assert rolled.steps == 4


def test_off_skin_heart_rate_is_not_shown():
    samples = [
        {"t": 2.0, "bpm": 35, "gsr": 40, "step": 0, "ir": 2_000},
        {"t": 7.0, "bpm": 35, "gsr": 41, "step": 0, "ir": 800},
    ]
    view = ten_second_trends(samples, now=10.0, history=10.0)
    assert view.bpm is None
    assert view.gsr == pytest.approx(40.5)
    html = render_trend_graphs(view)
    assert ">35<" not in html


def test_heart_rate_just_above_the_firmware_floor_is_not_a_beat():
    samples = [{"t": 8.0, "bpm": 35, "gsr": 10, "step": 0}]
    view = ten_second_trends(samples, now=10.0, history=10.0)
    assert view.bpm is None
