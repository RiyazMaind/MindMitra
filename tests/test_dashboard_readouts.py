"""Heart-rate and steps dashboard readouts.

The live page shows these instead of a raw BPM column and a lone step
count. A firmware BPM of 0 means "no beat", so it must never appear as
the displayed heart rate.
"""

import json
import math
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.dashboard.readouts import (
    TenSecondTrends,
    clicked_window_average,
    gsr_band,
    gsr_suggested_activity,
    gsr_suggestion,
    heart_rate_band,
    heart_rate_readout,
    heart_rate_suggested_activity,
    heart_rate_suggestion,
    held_display_bpm,
    live_rolling_average,
    live_sitting_seconds,
    live_step_count,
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
    assert "mm-spark" not in html
    assert "mm-bar" not in html
    assert ">70<" in html or ">74<" in html


def test_trend_graphs_show_bpm_gsr_and_steps_without_a_table():
    samples = [
        {"t": 1.0, "bpm": 70, "gsr": 400, "step": 0},
        {"t": 2.0, "bpm": 80, "gsr": 500, "step": 2},
    ]
    html = render_trend_graphs(
        ten_second_trends(samples, now=10.0, history=10.0),
        steps=2,
    )
    assert "Heart rate" in html
    assert "Skin response" in html
    assert "Steps" in html
    assert "20-second" in html
    assert "10-second" in html
    assert "<table" not in html
    assert "mm-spark" not in html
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


def test_trend_graphs_keep_the_readings_without_engineering_notes():
    samples = [
        {"t": 1.0, "bpm": 70, "gsr": 400, "step": 0},
        {"t": 2.0, "bpm": 80, "gsr": 500, "step": 2},
    ]
    html = render_trend_graphs(
        ten_second_trends(samples, now=10.0, history=10.0),
        steps=2,
    )
    assert "Heart rate" in html
    assert "Skin response" in html
    assert "Steps" in html
    assert "Unvalidated wrist estimate" not in html
    assert "Each bar is one finished" not in html
    assert "The scale stays wide" not in html


def _card(html: str, title: str) -> str:
    marker = f'mm-kicker">{title}'
    assert marker in html
    rest = html.split(marker, 1)[1]
    next_card = rest.find('mm-kicker">')
    return rest if next_card < 0 else rest[:next_card]


def test_ten_second_average_is_only_on_heart_rate_and_skin_response():
    samples = [
        {"t": 1.0, "bpm": 70, "gsr": 400, "step": 0},
        {"t": 2.0, "bpm": 80, "gsr": 500, "step": 2},
    ]
    html = render_trend_graphs(
        ten_second_trends(samples, now=10.0, history=10.0),
        steps=9,
    )
    heart = _card(html, "Heart rate")
    skin = _card(html, "Skin response")
    steps = _card(html, "Steps")
    assert "20-second average" in heart
    assert "10-second average" in skin
    assert "10-second" not in steps
    assert "20-second" not in steps
    assert "10 s" not in steps
    assert "in 10 s" not in steps


def test_steps_card_shows_the_live_total_not_the_10_second_count():
    samples = [
        {"t": 1.0, "bpm": 70, "gsr": 400, "step": 1},
        {"t": 2.0, "bpm": 80, "gsr": 500, "step": 1},
    ]
    html = render_trend_graphs(
        ten_second_trends(samples, now=10.0, history=10.0),
        steps=9,
    )
    steps = _card(html, "Steps")
    assert ">9<" in steps
    assert ">2<" not in steps


def test_live_step_count_is_blank_unless_the_sensor_is_live():
    assert live_step_count(_activity(steps=7, data_status=DataStatus.OK)) == 7
    assert live_step_count(_activity(steps=0, data_status=DataStatus.OK)) == 0
    assert live_step_count(_activity(steps=7, data_status=DataStatus.STALE)) is None
    assert live_step_count(_activity(steps=7, data_status=DataStatus.MISSING)) is None


def test_steps_card_stays_blank_when_the_live_count_is_missing():
    samples = [
        {"t": 1.0, "bpm": 70, "gsr": 400, "step": 1},
        {"t": 2.0, "bpm": 80, "gsr": 500, "step": 1},
    ]
    html = render_trend_graphs(
        ten_second_trends(samples, now=10.0, history=10.0),
        steps=None,
    )
    steps = _card(html, "Steps")
    assert "—" in steps
    assert ">0<" not in steps
    assert ">2<" not in steps


def test_activity_card_shows_walked_steps_and_sitting_time():
    samples = [
        {"t": 1.0, "bpm": 70, "gsr": 400, "step": 1},
        {"t": 2.0, "bpm": 80, "gsr": 500, "step": 1},
    ]
    html = render_trend_graphs(
        ten_second_trends(samples, now=10.0, history=10.0),
        steps=9,
        sitting_seconds=1350.0,
    )
    card = html.split('class="mm-card mm-steps"', 1)[1]
    assert ">9<" in card
    assert "22m 30s" in card
    assert "walked" in card.lower()
    assert "sitting" in card.lower()
    assert "Live count" not in card


def test_live_sitting_seconds_is_blank_unless_known_and_live():
    assert live_sitting_seconds(_activity(sedentary_seconds=90.0)) == 90.0
    assert live_sitting_seconds(_activity(sedentary_seconds=0.0)) == 0.0
    assert live_sitting_seconds(_activity(sedentary_seconds=None)) is None
    assert live_sitting_seconds(
        _activity(sedentary_seconds=90.0, data_status=DataStatus.STALE)
    ) is None
    assert live_sitting_seconds(
        _activity(sedentary_seconds=90.0, data_status=DataStatus.MISSING)
    ) is None


def test_heart_rate_and_skin_stay_unread_until_a_reading_is_taken():
    html = render_trend_graphs(None, steps=4, sitting_seconds=12.0)
    heart = _card(html, "Heart rate")
    skin = _card(html, "Skin response")
    steps = _card(html, "Steps")
    assert "—" in heart
    assert "—" in skin
    assert ">4<" in steps
    assert "92.1" not in html
    assert "20-second average" not in heart
    assert "10-second average" not in skin
    assert "wait 20 seconds" in heart
    assert "wait 10 seconds" in skin


def test_waiting_reading_shows_the_countdown_not_an_average():
    html = render_trend_graphs(
        None,
        steps=4,
        sitting_seconds=12.0,
        heart_waiting=7.2,
        skin_waiting=3.1,
        heart_ready=False,
        skin_ready=False,
    )
    heart = _card(html, "Heart rate")
    skin = _card(html, "Skin response")
    assert "Measuring... 7s left" in heart
    assert "Measuring... 3s left" in skin
    assert ">7<" in heart
    assert ">3<" in skin
    assert "20-second average" not in heart
    assert "10-second average" not in skin
    assert "—" not in heart
    assert "—" not in skin


def test_reading_cards_have_no_graphs():
    samples = [
        {"t": 1.0, "bpm": 70, "gsr": 400, "step": 0},
        {"t": 2.0, "bpm": 80, "gsr": 500, "step": 0},
    ]
    html = render_trend_graphs(
        ten_second_trends(samples, now=10.0, history=10.0),
        steps=4,
        sitting_seconds=12.0,
    )
    assert "mm-spark" not in html
    assert "mm-bar" not in html
    assert ">75<" in html
    assert ">450<" in html


def test_clicked_average_waits_ten_seconds_then_uses_that_window():
    samples = [
        {"t": 4.0, "bpm": 60, "gsr": 100, "ir": 120_000},
        {"t": 12.0, "bpm": 90, "gsr": 500, "ir": 120_000},
        {"t": 18.0, "bpm": 80, "gsr": 700, "ir": 120_000},
        {"t": 21.0, "bpm": 110, "gsr": 900, "ir": 120_000},
    ]
    waiting = clicked_window_average(samples, started_at=10.0, now=19.0)
    assert waiting is None
    done = clicked_window_average(samples, started_at=10.0, now=20.0)
    assert done.bpm == 85.0
    assert done.gsr == 600.0


def test_clicked_heart_rate_waits_twenty_seconds_then_uses_that_window():
    samples = _pulse_rows(0.0, 20.0, 75.0, 118.0)
    waiting = clicked_window_average(
        samples, started_at=0.0, now=19.0, window=20.0
    )
    assert waiting is None
    done = clicked_window_average(
        samples, started_at=0.0, now=20.0, window=20.0
    )
    assert done.bpm == pytest.approx(75.0, abs=4.0)


def test_clicked_reading_shows_heart_rate_and_skin_response():
    samples = [
        {"t": 1.0, "bpm": 70, "gsr": 400, "step": 0},
        {"t": 2.0, "bpm": 80, "gsr": 500, "step": 0},
    ]
    html = render_trend_graphs(
        ten_second_trends(samples, now=10.0, history=10.0),
        steps=4,
        sitting_seconds=12.0,
    )
    assert ">75<" in _card(html, "Heart rate")
    assert ">450<" in _card(html, "Skin response")


def test_heart_rate_band_labels_low_normal_and_high():
    assert heart_rate_band(None) is None
    assert heart_rate_band(55.0) == "low"
    assert heart_rate_band(60.0) == "normal"
    assert heart_rate_band(72.0) == "normal"
    assert heart_rate_band(100.0) == "normal"
    assert heart_rate_band(101.0) == "high"


def test_heart_rate_suggestion_only_for_high_and_low():
    assert heart_rate_suggestion(None) is None
    assert heart_rate_suggestion(72.0) is None
    high = heart_rate_suggestion(115.0)
    low = heart_rate_suggestion(52.0)
    assert high is not None and "Box breathing for 3 minutes" in high
    assert low is not None and "Neck and shoulder stretch" in low


def test_heart_rate_suggested_activity_ids_for_high_and_low():
    assert heart_rate_suggested_activity(None) is None
    assert heart_rate_suggested_activity(72.0) is None
    assert heart_rate_suggested_activity(115.0) == "box_breathing"
    assert heart_rate_suggested_activity(52.0) == "neck_shoulder_stretch"


def test_suggestions_rotate_to_activities_the_student_has_not_tried():
    # A high reading suits the relaxation need, and the least-used
    # activity for that need is the suggestion - so a student who has
    # already done box breathing is offered the next one instead.
    counts = {"box_breathing": 3}
    assert heart_rate_suggested_activity(115.0, counts=counts) == "slow_breathing"
    assert gsr_suggested_activity(1800.0, counts=counts) == "slow_breathing"
    # The low reading rotates through the tiredness need the same way.
    low_counts = {"neck_shoulder_stretch": 2}
    assert heart_rate_suggested_activity(52.0, counts=low_counts) == "seated_energizer"


def test_suggestion_sentence_names_the_rotated_activity():
    counts = {"box_breathing": 1}
    high = heart_rate_suggestion(115.0, counts=counts)
    assert high is not None and "Slow paced breathing for 2 minutes" in high
    skin = gsr_suggestion(1800.0, counts=counts)
    assert skin is not None and "Slow paced breathing" in skin


def test_normal_reading_suggests_nothing_whatever_the_counts():
    counts = {"box_breathing": 5, "slow_breathing": 5}
    assert heart_rate_suggested_activity(72.0, counts=counts) is None
    assert heart_rate_suggestion(72.0, counts=counts) is None
    assert gsr_suggested_activity(500.0, counts=counts) is None


def test_finished_heart_reading_shows_normal_band_without_a_suggestion():
    html = render_trend_graphs(
        TenSecondTrends(bpm=74.0, gsr=None, steps=None, points=()),
        heart_ready=True,
        skin_ready=False,
    )
    heart = _card(html, "Heart rate")
    assert ">74<" in heart
    assert "Normal" in heart
    assert "mm-band-normal" in heart
    assert "mm-suggest" not in heart


def test_high_heart_reading_shows_high_band_and_a_suggestion():
    html = render_trend_graphs(
        TenSecondTrends(bpm=118.0, gsr=None, steps=None, points=()),
        heart_ready=True,
        skin_ready=False,
    )
    heart = _card(html, "Heart rate")
    assert "High" in heart
    assert "mm-band-high" in heart
    assert "Box breathing" in heart


def test_low_heart_reading_shows_low_band_and_a_suggestion():
    html = render_trend_graphs(
        TenSecondTrends(bpm=54.0, gsr=None, steps=None, points=()),
        heart_ready=True,
        skin_ready=False,
    )
    heart = _card(html, "Heart rate")
    assert "Low" in heart
    assert "mm-band-low" in heart
    assert "Neck and shoulder stretch" in heart


def test_measuring_heart_card_has_no_band_or_suggestion_yet():
    html = render_trend_graphs(
        None,
        heart_waiting=12.0,
        skin_waiting=None,
        heart_ready=False,
        skin_ready=False,
    )
    heart = _card(html, "Heart rate")
    assert "Measuring" in heart
    assert "mm-band" not in heart
    assert "mm-suggest" not in heart


def test_gsr_band_labels_normal_and_high_but_never_low():
    assert gsr_band(None) is None
    assert gsr_band(450.0) == "normal"
    assert gsr_band(999.0) == "normal"
    assert gsr_band(1000.0) == "high"
    assert gsr_band(2400.0) == "high"


def test_finished_skin_reading_shows_adc_unit_and_normal_band():
    html = render_trend_graphs(
        TenSecondTrends(bpm=None, gsr=558.0, steps=None, points=()),
        heart_ready=False,
        skin_ready=True,
    )
    skin = _card(html, "Skin response")
    assert ">558<" in skin
    assert ">ADC<" in skin
    assert "Normal" in skin
    assert "mm-band-normal" in skin
    assert "mm-suggest" not in skin


def test_gsr_suggestion_only_for_a_high_reading():
    assert gsr_suggested_activity(None) is None
    assert gsr_suggested_activity(600.0) is None
    assert gsr_suggested_activity(1800.0) == "box_breathing"
    assert gsr_suggestion(None) is None
    assert gsr_suggestion(600.0) is None
    high = gsr_suggestion(1800.0)
    assert high is not None and "Box breathing" in high


def test_high_skin_reading_shows_high_band_and_suggests_an_activity():
    html = render_trend_graphs(
        TenSecondTrends(bpm=None, gsr=1800.0, steps=None, points=()),
        heart_ready=False,
        skin_ready=True,
    )
    skin = _card(html, "Skin response")
    assert ">1800<" in skin
    assert "High" in skin
    assert "mm-band-high" in skin
    assert "mm-suggest" in skin
    assert "Box breathing" in skin


def test_cards_follow_the_activity_counts_rotation():
    html = render_trend_graphs(
        TenSecondTrends(bpm=118.0, gsr=1800.0, steps=None, points=()),
        heart_ready=True,
        skin_ready=True,
        counts={"box_breathing": 1},
    )
    assert "Slow paced breathing" in _card(html, "Heart rate")
    assert "Slow paced breathing" in _card(html, "Skin response")


def test_measuring_skin_card_has_no_band_yet():
    html = render_trend_graphs(
        None,
        heart_waiting=None,
        skin_waiting=8.0,
        heart_ready=False,
        skin_ready=False,
    )
    skin = _card(html, "Skin response")
    assert "Measuring" in skin
    assert "mm-band" not in skin


def test_live_rolling_average_uses_the_latest_ten_seconds():
    samples = [
        {"t": 1.0, "bpm": 60, "gsr": 100, "ir": 120_000},
        {"t": 12.0, "bpm": 90, "gsr": 500, "ir": 120_000},
        {"t": 18.0, "bpm": 80, "gsr": 700, "ir": 120_000},
        {"t": 21.0, "bpm": 110, "gsr": 900, "ir": 120_000},
    ]
    view = live_rolling_average(samples, now=20.0)
    assert view.bpm == 85.0
    assert view.gsr == 600.0


def test_live_rolling_average_stays_blank_when_the_window_has_no_beat():
    samples = [
        {"t": 18.0, "bpm": 0, "gsr": 400, "ir": 120_000},
        {"t": 19.0, "bpm": 35, "gsr": 410, "ir": 1_500},
    ]
    view = live_rolling_average(samples, now=20.0)
    assert view.bpm is None
    assert view.gsr == 405.0


def test_activity_cards_show_live_readings_while_monitoring():
    html = render_trend_graphs(
        TenSecondTrends(bpm=72.0, gsr=410, steps=None, points=()),
        steps=3,
        sitting_seconds=8.0,
        heart_ready=True,
        skin_ready=True,
        monitoring=True,
    )
    heart = _card(html, "Heart rate")
    skin = _card(html, "Skin response")
    assert ">72<" in heart
    assert ">410<" in skin
    assert "Live during this activity" in heart
    assert "Live during this activity" in skin
    assert "Click the button" not in html
    assert "mm-spark" not in html
    assert "mm-bar" not in html


def test_activity_cards_stay_blank_until_a_live_reading_arrives():
    html = render_trend_graphs(
        TenSecondTrends(bpm=None, gsr=None, steps=None, points=()),
        steps=3,
        sitting_seconds=8.0,
        heart_ready=False,
        skin_ready=False,
        monitoring=True,
    )
    heart = _card(html, "Heart rate")
    skin = _card(html, "Skin response")
    assert "—" in heart
    assert "—" in skin
    assert "Live during this activity" in heart
    assert "Live during this activity" in skin
    assert ">0<" not in heart
    assert ">0<" not in skin


def test_unknown_sitting_time_stays_blank_not_zero():
    samples = [
        {"t": 1.0, "bpm": 70, "gsr": 400, "step": 0},
        {"t": 2.0, "bpm": 80, "gsr": 500, "step": 0},
    ]
    html = render_trend_graphs(
        ten_second_trends(samples, now=10.0, history=10.0),
        steps=4,
        sitting_seconds=None,
    )
    card = html.split('class="mm-card mm-steps"', 1)[1]
    assert ">4<" in card
    assert "—" in card
    assert "0s" not in card


def _pulse_rows(start, seconds, pulse_bpm, firmware_bpm, *, hz=25.0):
    """Wrist-like IR pulse with a separate, possibly jumpy, firmware BPM."""
    rows = []
    count = int(seconds * hz)
    for index in range(count):
        t = start + index / hz
        phase = 2.0 * math.pi * (pulse_bpm / 60.0) * (t - start)
        rows.append({
            "t": t,
            "bpm": firmware_bpm(t - start) if callable(firmware_bpm) else firmware_bpm,
            "gsr": 400,
            "ir": 120_000 + 900 * math.sin(phase),
            "step": 0,
        })
    return rows


def test_live_heart_rate_follows_the_pulse_when_firmware_bpm_jumps():
    samples = _pulse_rows(
        10.0,
        10.0,
        75.0,
        lambda age: 72.0 if age < 3 else (118.0 if age < 6 else 58.0),
    )
    view = live_rolling_average(samples, now=20.0)
    assert view.bpm == pytest.approx(75.0, abs=4.0)


def test_clicked_heart_rate_follows_the_pulse_when_firmware_bpm_jumps():
    samples = _pulse_rows(
        10.0,
        20.0,
        75.0,
        lambda age: 130.0 if age < 5 else 61.0,
    )
    view = clicked_window_average(
        samples, started_at=10.0, now=30.0, window=20.0
    )
    assert view.bpm == pytest.approx(75.0, abs=4.0)


def test_live_heart_rate_ignores_a_short_burst_of_doubled_peaks():
    samples = _pulse_rows(0.0, 10.0, 75.0, 118.0)
    # A few extra peaks make some intervals look twice as fast.
    for row in samples:
        age = row["t"]
        if 4.0 <= age <= 4.2 or 6.4 <= age <= 6.6:
            row["ir"] += 700
    view = live_rolling_average(samples, now=10.0)
    assert view.bpm is None or view.bpm == pytest.approx(75.0, abs=6.0)
    assert view.bpm != pytest.approx(150.0, abs=8.0)


def test_held_heart_rate_covers_a_short_blank_gap_only():
    assert held_display_bpm(None, 74.0, 10.0, 12.5) == 74.0
    assert held_display_bpm(None, 74.0, 10.0, 15.0) is None
    assert held_display_bpm(71.0, 74.0, 10.0, 12.0) == 71.0
    assert held_display_bpm(None, None, None, 12.0) is None


def test_live_heart_rate_stays_steady_across_half_second_updates():
    samples = _pulse_rows(
        0.0,
        16.0,
        78.0,
        lambda age: 80.0 if age < 8 else 125.0,
    )
    first = live_rolling_average(samples, now=14.0)
    second = live_rolling_average(samples, now=14.5)
    third = live_rolling_average(samples, now=15.0)
    assert first.bpm == pytest.approx(78.0, abs=4.0)
    assert second.bpm == pytest.approx(first.bpm, abs=2.0)
    assert third.bpm == pytest.approx(first.bpm, abs=2.0)


def test_weaker_sitting_pulse_still_reports_heart_rate():
    samples = json.loads(
        (Path(__file__).parent / "fixtures" / "wrist_pulse_weak_sitting.json").read_text(
            encoding="utf-8"
        )
    )
    view = clicked_window_average(
        samples, started_at=0.0, now=20.0, window=20.0
    )
    assert view.bpm == pytest.approx(71.4, abs=4.0)
    assert view.gsr is None


def test_live_sitting_pulse_reports_heart_rate_when_the_frequency_peak_is_thin():
    """A still wrist can time beats near 75 bpm while the spectrum is split.

    Bluetooth delivery bunches the host clock, and the frequency peak can
    sit just under the share gate. The card must use the device sample
    clock and still show the beat, not the firmware number near 50.
    """
    samples = json.loads(
        (Path(__file__).parent / "fixtures" / "wrist_pulse_live_sitting_blank.json").read_text(
            encoding="utf-8"
        )
    )
    view = clicked_window_average(
        samples, started_at=0.0, now=20.0, window=20.0
    )
    assert view.bpm == pytest.approx(75.0, abs=4.0)
    assert view.bpm != pytest.approx(53.6, abs=3.0)
    assert view.gsr == pytest.approx(810.0, abs=30.0)


def test_live_activity_pulse_keeps_heart_rate_when_beat_peaks_are_unclear():
    """A live Bluetooth wrist can repeat near 60 bpm while peak timing fails.

    During an activity the card follows that repeating pulse. A missing
    beat-interval reading stays usable when the frequency check and the
    repeating-period check agree. The firmware number is not used.
    """
    samples = json.loads(
        (Path(__file__).parent / "fixtures" / "wrist_pulse_live_activity_blank.json").read_text(
            encoding="utf-8"
        )
    )
    now = samples[0]["t"] + 12.0
    view = live_rolling_average(samples, now, window=20.0)
    assert view.bpm == pytest.approx(58.0, abs=5.0)
    assert view.bpm != pytest.approx(125.0, abs=8.0)


def test_live_activity_pulse_keeps_a_consistent_beat_when_the_pulse_is_a_little_weak():
    """The same live wrist pulse can sit just under the old amplitude gate.

    Beat timing, the frequency check, and the repeating period still agree,
    so the activity card keeps that heart rate.
    """
    samples = json.loads(
        (Path(__file__).parent / "fixtures" / "wrist_pulse_live_activity_blank.json").read_text(
            encoding="utf-8"
        )
    )
    now = samples[0]["t"] + 20.0
    view = live_rolling_average(samples, now, window=20.0)
    assert view.bpm == pytest.approx(58.0, abs=5.0)
    assert view.bpm != pytest.approx(125.0, abs=8.0)


def test_live_activity_pulse_follows_the_repeating_period_when_the_spectrum_doubles():
    """A live activity pulse can keep a steady repeat near 60 bpm.

    The frequency peak may jump to twice that rate, and beat peaks may
    disappear. The card follows the repeating period, not the firmware
    number near 125.
    """
    samples = json.loads(
        (Path(__file__).parent / "fixtures" / "wrist_pulse_live_activity_blank.json").read_text(
            encoding="utf-8"
        )
    )
    now = samples[0]["t"] + 34.0
    view = live_rolling_average(samples, now, window=20.0)
    assert view.bpm == pytest.approx(58.0, abs=5.0)
    assert view.bpm != pytest.approx(125.0, abs=8.0)


def test_live_activity_pulse_keeps_sixty_when_the_repeat_locks_near_forty_five():
    """A live activity pulse can keep beat intervals near 60 bpm.

    The repeating period and the frequency peak may both sit near 45.
    The card follows the beat intervals, not that slower lock.
    """
    samples = json.loads(
        (Path(__file__).parent / "fixtures" / "wrist_pulse_live_activity_half.json").read_text(
            encoding="utf-8"
        )
    )
    now = samples[0]["t"] + 22.0
    view = live_rolling_average(samples, now, window=20.0)
    assert view.bpm == pytest.approx(60.0, abs=5.0)
    assert view.bpm != pytest.approx(45.5, abs=2.0)


def test_live_activity_pulse_keeps_an_agreeing_beat_when_the_wave_is_a_little_small():
    """A live activity pulse can sit just under amplitude 20.

    Beat timing, the frequency check, and the repeating period still agree
    near 65 bpm, so the activity card keeps that heart rate.
    """
    samples = json.loads(
        (Path(__file__).parent / "fixtures" / "wrist_pulse_live_activity_weak_agree.json").read_text(
            encoding="utf-8"
        )
    )
    now = samples[0]["t"] + 42.0
    view = live_rolling_average(samples, now, window=20.0)
    assert view.bpm == pytest.approx(65.0, abs=5.0)


def test_live_activity_pulse_does_not_publish_forty_five_when_motion_breaks_the_beats():
    """Wrist motion can make the repeating period sit near 45 bpm.

    The beat intervals are no longer consistent, so the card does not
    publish that slower lock as the heart rate.
    """
    samples = json.loads(
        (Path(__file__).parent / "fixtures" / "wrist_pulse_live_activity_motion.json").read_text(
            encoding="utf-8"
        )
    )
    now = samples[0]["t"] + 32.0
    view = live_rolling_average(samples, now, window=20.0)
    assert view.bpm is None or view.bpm == pytest.approx(62.0, abs=6.0)
    assert view.bpm != pytest.approx(45.5, abs=2.0)


def test_live_activity_pulse_recovers_when_bluetooth_drops_samples_without_clock_gaps():
    """Bluetooth can drop wrist samples while the device clock still steps by 40 ms.

    The 20-second window then holds only about 13 seconds of device time.
    The card still reports the wrist pulse near 60 bpm, not a blank.
    """
    samples = json.loads(
        (Path(__file__).parent / "fixtures" / "wrist_pulse_live_activity_dropped.json").read_text(
            encoding="utf-8"
        )
    )
    now = samples[-1]["t"]
    view = live_rolling_average(samples, now, window=20.0)
    assert view.bpm == pytest.approx(58.0, abs=6.0)


def test_live_activity_pulse_keeps_the_recent_beat_when_the_wave_gets_weaker():
    """During an activity the wrist pulse can drop under the usual amplitude.

    The repeating period and the frequency check still agree near 62 bpm.
    Once that beat is already on screen, the card keeps it instead of
    going blank. A weak window with no recent beat stays blank.
    """
    samples = json.loads(
        (Path(__file__).parent / "fixtures" / "wrist_pulse_live_activity_weak_blank.json").read_text(
            encoding="utf-8"
        )
    )
    now = samples[-1]["t"]
    kept = live_rolling_average(samples, now, window=20.0, near_bpm=62.5)
    blank = live_rolling_average(samples, now, window=20.0)
    assert kept.bpm == pytest.approx(62.5, abs=5.0)
    assert blank.bpm is None


def test_live_activity_pulse_follows_the_repeat_when_beat_timing_jumps():
    """A weaker activity window can time beats near 100 bpm.

    The frequency check and the repeating period still agree near 62 bpm.
    The card follows that repeating pulse, not the jumped beat interval.
    """
    samples = json.loads(
        (Path(__file__).parent / "fixtures" / "wrist_pulse_live_activity_weak_blank.json").read_text(
            encoding="utf-8"
        )
    )
    now = samples[0]["t"] + 36.0
    view = live_rolling_average(samples, now, window=20.0, near_bpm=62.5)
    assert view.bpm == pytest.approx(62.5, abs=5.0)
    assert view.bpm != pytest.approx(100.0, abs=6.0)


def test_weak_wrist_noise_does_not_show_the_firmware_bpm():
    samples = []
    for index in range(250):
        t = index / 25.0
        samples.append({
            "t": t,
            "bpm": 132.8,
            "gsr": 20,
            "ir": 139_700 + 12 * math.sin(index * 1.7) + 8 * math.sin(index * 0.37),
            "step": 0,
        })
    view = live_rolling_average(samples, now=samples[-1]["t"])
    assert view.bpm is None


def test_dicrotic_notch_does_not_double_the_heart_rate():
    samples = _pulse_rows(0.0, 20.0, 75.0, 140.0)
    period = 60.0 / 75.0
    for row in samples:
        phase = row["t"] % period
        if 0.26 <= phase <= 0.32:
            row["ir"] += 420
    view = clicked_window_average(
        samples, started_at=0.0, now=20.0, window=20.0
    )
    assert view.bpm == pytest.approx(75.0, abs=4.0)
    assert view.bpm != pytest.approx(150.0, abs=8.0)


def test_clicked_heart_rate_stays_blank_when_beats_are_not_consistent():
    samples = []
    for index in range(500):
        t = index / 25.0
        # Alternating short and long gaps are not a steady pulse.
        wobble = 900 * math.sin(2.0 * math.pi * (1.1 if int(t) % 2 == 0 else 2.2) * t)
        samples.append({
            "t": t,
            "bpm": 126.0,
            "gsr": 400,
            "ir": 120_000 + wobble,
            "step": 0,
        })
    view = clicked_window_average(
        samples, started_at=0.0, now=20.0, window=20.0
    )
    assert view.bpm is None


def test_failed_measure_keeps_the_last_heart_rate_and_skin_response():
    from app.dashboard.readouts import held_measure

    assert held_measure(None, 71.4) == 71.4
    assert held_measure(None, 558) == 558
    assert held_measure(78.9, 71.4) == 78.9
    assert held_measure(None, None) is None


def test_empty_click_window_keeps_the_previous_measure():
    from app.dashboard.readouts import reading_after_click

    samples = [
        {"t": 1.0, "bpm": 72, "gsr": 540, "ir": 120_000, "step": 0},
        {"t": 2.0, "bpm": 74, "gsr": 560, "ir": 120_000, "step": 0},
    ]
    heart = reading_after_click(
        samples, started_at=30.0, now=50.0, window=20.0, field="bpm", previous=71.4
    )
    skin = reading_after_click(
        samples, started_at=40.0, now=50.0, window=10.0, field="gsr", previous=558
    )
    assert heart == 71.4
    assert skin == 558


def test_rail_skin_window_does_not_keep_the_previous_reading():
    from app.dashboard.readouts import reading_after_click

    samples = [
        {"t": 41.0, "bpm": 72, "gsr": 0, "ir": 120_000, "step": 0},
        {"t": 45.0, "bpm": 73, "gsr": 0, "ir": 120_000, "step": 0},
        {"t": 49.0, "bpm": 73, "gsr": 0, "ir": 120_000, "step": 0},
    ]
    skin = reading_after_click(
        samples, started_at=40.0, now=50.0, window=10.0, field="gsr", previous=769
    )
    assert skin is None


def test_rail_low_skin_response_stays_blank_instead_of_zero():
    samples = [
        {"t": 1.0, "bpm": 70, "gsr": 0, "ir": 120_000},
        {"t": 2.0, "bpm": 72, "gsr": 0, "ir": 120_000},
        {"t": 3.0, "bpm": 71, "gsr": 0, "ir": 120_000},
    ]
    view = clicked_window_average(samples, started_at=0.0, now=10.0, window=10.0)
    assert view.gsr is None
    html = render_trend_graphs(
        TenSecondTrends(bpm=None, gsr=558, steps=None, points=()),
        heart_ready=False,
        skin_ready=True,
    )
    skin = _card(html, "Skin response")
    assert ">558<" in skin
    assert ">0<" not in skin
    assert "—" not in skin


def test_rail_high_skin_response_stays_blank():
    samples = [
        {"t": 1.0, "bpm": 70, "gsr": 4095, "ir": 120_000},
        {"t": 2.0, "bpm": 72, "gsr": 4080, "ir": 120_000},
    ]
    view = clicked_window_average(samples, started_at=0.0, now=10.0, window=10.0)
    assert view.gsr is None


def test_activity_holds_the_first_usable_measure_and_does_not_follow_live_updates():
    from app.dashboard.readouts import held_activity_measure

    assert held_activity_measure(None, 75.0) == 75.0
    assert held_activity_measure(75.0, 80.0) == 75.0
    assert held_activity_measure(312, 400) == 312
    assert held_activity_measure(None, None) is None


def test_empty_first_measure_keeps_looking_instead_of_freezing_at_zero():
    from app.dashboard.readouts import finish_click_measure

    value, waiting = finish_click_measure(
        [],
        started_at=0.0,
        now=20.0,
        window=20.0,
        field="bpm",
        previous=None,
    )
    assert value is None
    assert waiting is not None
    assert waiting > 0.0
    html = render_trend_graphs(
        None,
        heart_waiting=waiting,
        heart_ready=False,
        skin_ready=False,
    )
    heart = _card(html, "Heart rate")
    assert "—" not in heart
    assert "Measuring..." in heart
    assert "Measuring... 0s left" not in heart


def test_empty_first_measure_stops_after_the_extra_look():
    from app.dashboard.readouts import finish_click_measure

    value, waiting = finish_click_measure(
        [],
        started_at=0.0,
        now=40.0,
        window=20.0,
        field="bpm",
        previous=None,
    )
    assert value is None
    assert waiting is None
    html = render_trend_graphs(
        None,
        heart_waiting=waiting,
        heart_ready=False,
        skin_ready=False,
    )
    heart = _card(html, "Heart rate")
    assert "Measuring..." not in heart
    assert "Measuring... 0s left" not in heart
    assert "wait 20 seconds" in heart


def test_late_pulse_during_the_extra_look_still_settles_heart_rate():
    from app.dashboard.readouts import finish_click_measure

    samples = _pulse_rows(21.0, 20.0, 75.0, 72.0)
    waiting_value, waiting = finish_click_measure(
        samples,
        started_at=0.0,
        now=20.0,
        window=20.0,
        field="bpm",
        previous=None,
    )
    assert waiting_value is None
    assert waiting is not None and waiting > 0.0
    value, done = finish_click_measure(
        samples,
        started_at=0.0,
        now=40.0,
        window=20.0,
        field="bpm",
        previous=None,
    )
    assert done is None
    assert value == pytest.approx(75.0, abs=4.0)


def test_empty_remeasure_keeps_the_last_number_on_the_card():
    from app.dashboard.readouts import finish_click_measure

    value, waiting = finish_click_measure(
        [],
        started_at=30.0,
        now=50.0,
        window=20.0,
        field="bpm",
        previous=75.0,
    )
    assert value == 75.0
    assert waiting is None
    html = render_trend_graphs(
        TenSecondTrends(bpm=value, gsr=None, steps=None, points=()),
        heart_ready=True,
        skin_ready=False,
    )
    heart = _card(html, "Heart rate")
    assert ">75<" in heart
    assert "—" not in heart


def test_ready_measure_cards_do_not_render_a_blank_dash():
    html = render_trend_graphs(
        TenSecondTrends(bpm=75.0, gsr=312, steps=None, points=()),
        heart_ready=True,
        skin_ready=True,
    )
    heart = _card(html, "Heart rate")
    skin = _card(html, "Skin response")
    assert ">75<" in heart
    assert ">312<" in skin
    assert "—" not in heart
    assert "—" not in skin


def test_removed_gsr_pads_clear_the_held_skin_reading():
    from app.dashboard.readouts import held_skin_measure, skin_contact_state

    samples = [
        {"t": 48.0, "bpm": 72, "gsr": 0, "ir": 120_000, "step": 0},
        {"t": 49.5, "bpm": 73, "gsr": 8, "ir": 120_000, "step": 0},
    ]
    assert skin_contact_state(samples, now=50.0) is False
    assert held_skin_measure(769, samples, now=50.0) is None


def test_skin_card_shows_no_contact_instead_of_a_held_number():
    html = render_trend_graphs(
        TenSecondTrends(bpm=71.4, gsr=769, steps=None, points=()),
        heart_ready=True,
        skin_ready=True,
        skin_contact=False,
    )
    skin = _card(html, "Skin response")
    assert "769" not in skin
    assert "No contact" in skin
    assert "—" not in skin


def test_rail_click_does_not_stay_on_measuring_zero():
    from app.dashboard.readouts import finish_click_measure

    samples = [
        {"t": 1.0, "bpm": 72, "gsr": 0, "ir": 120_000, "step": 0},
        {"t": 9.0, "bpm": 73, "gsr": 0, "ir": 120_000, "step": 0},
    ]
    value, waiting = finish_click_measure(
        samples,
        started_at=0.0,
        now=10.0,
        window=10.0,
        field="gsr",
        previous=769,
    )
    assert value is None
    assert waiting is None


def test_off_wrist_heart_rate_does_not_keep_the_previous_reading():
    from app.dashboard.readouts import reading_after_click

    samples = [
        {"t": 31.0, "bpm": 72, "gsr": 540, "ir": 1_800, "step": 0},
        {"t": 40.0, "bpm": 35, "gsr": 540, "ir": 900, "step": 0},
        {"t": 49.0, "bpm": 35, "gsr": 540, "ir": 1_200, "step": 0},
    ]
    heart = reading_after_click(
        samples, started_at=30.0, now=50.0, window=20.0, field="bpm", previous=71.4
    )
    assert heart is None


def test_removed_wrist_clears_the_held_heart_rate():
    from app.dashboard.readouts import heart_contact_state, held_heart_measure

    samples = [
        {"t": 48.0, "bpm": 72, "gsr": 540, "ir": 2_000, "step": 0},
        {"t": 49.5, "bpm": 35, "gsr": 540, "ir": 800, "step": 0},
    ]
    assert heart_contact_state(samples, now=50.0) is False
    assert held_heart_measure(71.4, samples, now=50.0) is None


def test_heart_card_shows_no_contact_instead_of_a_held_bpm():
    html = render_trend_graphs(
        TenSecondTrends(bpm=71.4, gsr=382, steps=None, points=()),
        heart_ready=True,
        skin_ready=True,
        heart_contact=False,
    )
    heart = _card(html, "Heart rate")
    assert "71.4" not in heart
    assert "No contact" in heart
    assert "—" not in heart


def test_empty_skin_measure_does_not_freeze_at_zero():
    from app.dashboard.readouts import finish_click_measure

    value, waiting = finish_click_measure(
        [],
        started_at=0.0,
        now=10.0,
        window=10.0,
        field="gsr",
        previous=None,
    )
    assert value is None
    assert waiting is not None
    assert waiting > 0.0
    later, done = finish_click_measure(
        [],
        started_at=0.0,
        now=20.0,
        window=10.0,
        field="gsr",
        previous=None,
    )
    assert later is None
    assert done is None


def test_off_wrist_click_does_not_stay_on_measuring_zero():
    from app.dashboard.readouts import finish_click_measure

    samples = [
        {"t": 1.0, "bpm": 35, "gsr": 540, "ir": 1_500, "step": 0},
        {"t": 19.0, "bpm": 35, "gsr": 540, "ir": 900, "step": 0},
    ]
    value, waiting = finish_click_measure(
        samples,
        started_at=0.0,
        now=20.0,
        window=20.0,
        field="bpm",
        previous=71.4,
    )
    assert value is None
    assert waiting is None


def test_skin_response_averages_only_contact_readings():
    samples = [
        {"t": 1.0, "bpm": 70, "gsr": 0, "ir": 120_000},
        {"t": 2.0, "bpm": 72, "gsr": 400, "ir": 120_000},
        {"t": 3.0, "bpm": 71, "gsr": 420, "ir": 120_000},
        {"t": 4.0, "bpm": 70, "gsr": 20, "ir": 120_000},
    ]
    view = clicked_window_average(samples, started_at=0.0, now=10.0, window=10.0)
    assert view.gsr == pytest.approx(410.0)
