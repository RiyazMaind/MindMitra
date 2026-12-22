"""Readings collected during a guided activity, and the graph after it.

The device is read for the whole activity. The graph shows how those
readings moved. A missing beat or a disconnected pad stays blank. The
student's answer is still what says how much the activity helped.
"""

import json
from pathlib import Path

from app.dashboard.insights import help_amount_sentence
from app.dashboard.session_trace import (
    collect_activity_samples,
    render_session_graph,
    session_trace_points,
)


def _row(t, bpm, gsr, *, ir=120_000, step=0):
    return {"t": t, "bpm": bpm, "gsr": gsr, "ir": ir, "step": step}


def test_collection_keeps_readings_from_the_activity_start():
    existing = [_row(12.0, 80, 400)]
    trace = [
        _row(8.0, 90, 500),
        _row(12.0, 80, 400),
        _row(13.5, 78, 390),
        _row(15.0, 76, 380),
    ]
    kept = collect_activity_samples(existing, trace, started_at=10.0)
    times = [row["t"] for row in kept]
    assert times == [12.0, 13.5, 15.0]
    assert kept[-1]["bpm"] == 76
    assert kept[-1]["gsr"] == 380


def test_collection_does_not_repeat_a_sample_already_kept():
    existing = [_row(12.0, 80, 400), _row(13.5, 78, 390)]
    trace = [_row(12.0, 80, 400), _row(13.5, 78, 390), _row(14.0, 77, 385)]
    kept = collect_activity_samples(existing, trace, started_at=10.0)
    assert [row["t"] for row in kept] == [12.0, 13.5, 14.0]


def test_collection_leaves_a_missing_beat_blank():
    kept = collect_activity_samples(
        [],
        [_row(11.0, None, 400), _row(12.0, 0, 410)],
        started_at=10.0,
    )
    assert kept[0]["bpm"] is None
    assert kept[1]["bpm"] == 0


def test_session_points_follow_the_activity_in_order():
    samples = [
        _row(10.0, 84, 420),
        _row(14.0, 82, 410),
        _row(20.0, 76, 380),
        _row(24.0, 74, 370),
        _row(30.0, 72, 360),
        _row(34.0, 70, 350),
    ]
    points = session_trace_points(samples, started_at=10.0, ended_at=40.0, window=10.0)
    assert len(points) == 3
    assert points[0].heart == 83.0
    assert points[0].gsr == 415.0
    assert points[1].heart == 75.0
    assert points[1].gsr == 375.0
    assert points[2].heart == 71.0
    assert points[2].gsr == 355.0
    assert points[0].elapsed == 0.0
    assert points[1].elapsed == 10.0
    assert points[2].elapsed == 20.0


def test_a_window_with_no_beat_stays_blank_on_the_graph():
    samples = [
        _row(10.0, 0, 400, ir=1_500),
        _row(14.0, 35, 410, ir=1_500),
        _row(20.0, 72, 380),
        _row(24.0, 70, 370),
    ]
    points = session_trace_points(samples, started_at=10.0, ended_at=30.0, window=10.0)
    assert points[0].heart is None
    assert points[1].heart == 71.0
    html = render_session_graph(points, duration_seconds=20.0)
    assert "mm-gap" in html
    assert ">35<" not in html
    assert ">0<" not in html


def test_session_graph_shows_heart_rate_and_skin_response_over_time():
    samples = [
        _row(10.0, 84, 420),
        _row(14.0, 82, 410),
        _row(20.0, 72, 360),
        _row(24.0, 70, 350),
    ]
    points = session_trace_points(samples, started_at=10.0, ended_at=30.0, window=10.0)
    html = render_session_graph(points, duration_seconds=20.0)
    assert "Heart rate" in html
    assert "Skin response" in html
    assert "mm-session-graph" in html
    assert "mm-bar" in html
    assert "0:00" in html
    assert "0:20" in html
    assert "83" in html or "84" in html
    assert "71" in html or "70" in html
    assert "415" in html or "420" in html
    assert "355" in html or "350" in html


def test_session_graph_keeps_heart_rate_from_a_live_activity_pulse():
    """A live Bluetooth activity can pulse steadily while 10-second slices go blank.

    The graph uses a longer heart-rate window so those slices still show
    the repeating beat, not the jumpy firmware number.
    """
    samples = json.loads(
        (Path(__file__).parent / "fixtures" / "wrist_pulse_live_activity_blank.json").read_text(
            encoding="utf-8"
        )
    )
    points = session_trace_points(
        samples,
        started_at=samples[0]["t"],
        ended_at=samples[-1]["t"],
    )
    hearts = [point.heart for point in points if point.heart is not None]
    assert len(hearts) >= 3
    assert all(50.0 <= heart <= 70.0 for heart in hearts)


def test_session_graph_says_when_no_readings_were_collected():
    html = render_session_graph((), duration_seconds=60.0)
    assert "No readings" in html
    assert "mm-bar" not in html


def test_help_amount_stays_the_students_answer():
    assert help_amount_sentence(True, 0.8) == (
        "This activity helped. You rated how you feel now as 8 out of 10."
    )
    assert help_amount_sentence(False, 0.2) == (
        "This activity did not help. You rated how you feel now as 2 out of 10."
    )
