"""Insights shown after a guided activity.

The student's own answer is what says whether it helped. Heart rate and
GSR are before/after observations. Past help counts only sessions the
student marked as helped.
"""

from app.dashboard.insights import build_session_insight, help_amount_sentence


def _history(*rows):
    return list(rows)


def test_shows_heart_rate_and_gsr_change_and_the_students_answer():
    insight = build_session_insight(
        activity_name="Box breathing",
        activity_id="box_breathing",
        helped=True,
        heart_before=80,
        heart_after=74,
        gsr_before=400,
        gsr_after=360,
        comparison_steady=True,
        history=[],
        activity_names={},
    )
    assert insight.helped_sentence.startswith("You said this helped.")
    assert "lower" in insight.helped_sentence.lower()
    assert "80" in insight.helped_sentence and "74" in insight.helped_sentence
    assert "400" in insight.helped_sentence and "360" in insight.helped_sentence
    assert "did not move the same way" not in insight.helped_sentence.lower()
    assert "80" in insight.heart_sentence
    assert "74" in insight.heart_sentence
    assert "-6" in insight.heart_sentence
    assert "400" in insight.gsr_sentence
    assert "360" in insight.gsr_sentence
    assert insight.past == ()
    assert "first logged session" in insight.past_sentence
    assert any("separate" in line.lower() or "not proof" in line.lower() for line in insight.lines)


def test_missing_beat_is_stated_instead_of_a_fake_zero():
    insight = build_session_insight(
        activity_name="Stretch",
        activity_id="stretch",
        helped=False,
        heart_before=None,
        heart_after=70,
        gsr_before=200,
        gsr_after=200,
        comparison_steady=False,
        history=[],
        activity_names={},
    )
    assert insight.helped_sentence.startswith("You said this did not help.")
    assert "could not be compared" in insight.helped_sentence.lower()
    assert "no steady beat" in insight.heart_sentence.lower()
    assert "0 bpm" not in insight.heart_sentence
    assert "less steady" in " ".join(insight.lines).lower()


def test_a_little_help_is_not_counted_as_a_yes_or_a_no():
    insight = build_session_insight(
        activity_name="Walk",
        activity_id="walk",
        helped=None,
        heart_before=72,
        heart_after=72,
        gsr_before=None,
        gsr_after=None,
        comparison_steady=True,
        history=[],
        activity_names={},
    )
    assert insight.helped_sentence.startswith("You said it helped a little.")
    assert "same" in insight.helped_sentence.lower()
    assert "72" in insight.helped_sentence
    assert "could not be compared" in insight.helped_sentence.lower()
    assert "same" in insight.heart_sentence.lower()
    assert "could not be compared" in insight.gsr_sentence.lower()


class _DatabaseRow:
    """A row that supports item access and is not a mapping, like sqlite3.Row."""

    def __init__(self, data):
        self._data = data

    def __getitem__(self, key):
        return self._data[key]


def test_past_help_reads_database_rows():
    history = [
        _DatabaseRow(
            {"response_id": 1, "activity_id": "slow_breathing", "subjective_helped": 1}
        ),
        _DatabaseRow(
            {"response_id": 2, "activity_id": "slow_breathing", "subjective_helped": 1}
        ),
    ]
    insight = build_session_insight(
        activity_name="Box breathing",
        activity_id="box_breathing",
        helped=True,
        heart_before=80,
        heart_after=76,
        gsr_before=300,
        gsr_after=280,
        comparison_steady=True,
        history=history,
        activity_names={"slow_breathing": "Slow paced breathing"},
    )
    assert insight.past[0].activity_name == "Slow paced breathing"
    assert insight.past[0].helped_count == 2
    assert "2 of 2" in insight.past_sentence
    assert "first logged session" not in insight.past_sentence.lower()


def test_past_help_counts_only_sessions_marked_helped():
    history = [
        {"response_id": 1, "activity_id": "box_breathing", "subjective_helped": 1},
        {"response_id": 2, "activity_id": "box_breathing", "subjective_helped": 0},
        {"response_id": 3, "activity_id": "box_breathing", "subjective_helped": None},
        {"response_id": 4, "activity_id": "stretch", "subjective_helped": 1},
    ]
    insight = build_session_insight(
        activity_name="Box breathing",
        activity_id="box_breathing",
        helped=True,
        heart_before=80,
        heart_after=76,
        gsr_before=300,
        gsr_after=280,
        comparison_steady=True,
        history=history,
        activity_names={
            "box_breathing": "Box breathing",
            "stretch": "Neck stretch",
        },
    )
    assert insight.past[0].activity_name == "Box breathing"
    assert insight.past[0].helped_count == 1
    assert insight.past[0].tried_count == 3
    assert insight.past[1].activity_name == "Neck stretch"
    assert "Box breathing" in insight.past_sentence
    assert "1 of 3" in insight.past_sentence
    assert any("helped before" in line.lower() for line in insight.lines)


def test_steps_are_shown_with_the_other_changes():
    insight = build_session_insight(
        activity_name="Walk",
        activity_id="walk",
        helped=True,
        heart_before=90,
        heart_after=84,
        gsr_before=500,
        gsr_after=480,
        comparison_steady=True,
        history=[],
        activity_names={},
        steps_before=2,
        steps_after=11,
    )
    assert "2" in insight.steps_sentence
    assert "11" in insight.steps_sentence
    assert "+9" in insight.steps_sentence


def test_earlier_sessions_that_did_not_help_are_not_called_the_first():
    insight = build_session_insight(
        activity_name="Walk",
        activity_id="walk",
        helped=False,
        heart_before=70,
        heart_after=70,
        gsr_before=200,
        gsr_after=210,
        comparison_steady=True,
        history=[
            {"response_id": 1, "activity_id": "walk", "subjective_helped": 0},
        ],
        activity_names={"walk": "Walk"},
    )
    assert "first logged session" not in insight.past_sentence.lower()
    assert "not yet" in insight.past_sentence.lower()


def test_a_higher_heart_rate_is_named_when_you_said_it_helped():
    insight = build_session_insight(
        activity_name="Box breathing",
        activity_id="box_breathing",
        helped=True,
        heart_before=70,
        heart_after=82,
        gsr_before=300,
        gsr_after=340,
        comparison_steady=True,
        history=[],
        activity_names={},
    )
    text = insight.helped_sentence.lower()
    assert "you said this helped" in text
    assert "higher" in text
    assert "did not move the same way" in text
    assert "70" in insight.helped_sentence and "82" in insight.helped_sentence
    assert "300" in insight.helped_sentence and "340" in insight.helped_sentence


def test_a_lower_heart_rate_does_not_override_a_no():
    insight = build_session_insight(
        activity_name="Stretch",
        activity_id="stretch",
        helped=False,
        heart_before=80,
        heart_after=70,
        gsr_before=200,
        gsr_after=200,
        comparison_steady=True,
        history=[],
        activity_names={},
    )
    text = insight.helped_sentence.lower()
    assert "did not help" in text
    assert "lower" in text
    assert "did not move the same way" in text
    assert "this helped." not in text


def test_live_trace_change_ignores_a_missing_beat_and_counts_steps():
    from app.dashboard.insights import trace_levels

    levels = trace_levels(
        [
            {"bpm": 0, "gsr": 100, "step": 0},
            {"bpm": 80, "gsr": 110, "step": 1},
            {"bpm": 70, "gsr": 900, "step": 0},
            {"bpm": 72, "gsr": 120, "step": 1},
        ]
    )
    assert levels.heart == 72
    assert levels.gsr == 115
    assert levels.steps == 2


def test_help_amount_uses_the_students_answer_and_rating():
    assert help_amount_sentence(True, 0.8) == (
        "This activity helped. You rated how you feel now as 8 out of 10."
    )
    assert help_amount_sentence(None, 0.6) == (
        "This activity helped a little. You rated how you feel now as 6 out of 10."
    )
    assert help_amount_sentence(False, 0.3) == (
        "This activity did not help. You rated how you feel now as 3 out of 10."
    )


def test_help_amount_does_not_invent_a_rating():
    assert help_amount_sentence(True, None) == "This activity helped."
    assert "out of 10" not in help_amount_sentence(False, None)


def test_live_trace_leaves_rail_skin_response_blank():
    from app.dashboard.insights import trace_levels

    levels = trace_levels(
        [
            {"bpm": 70, "gsr": 0, "step": 0, "ir": 120_000},
            {"bpm": 72, "gsr": 0, "step": 0, "ir": 120_000},
            {"bpm": 71, "gsr": 20, "step": 0, "ir": 120_000},
        ]
    )
    assert levels.gsr is None


def test_live_trace_ignores_an_off_skin_heart_rate():
    from app.dashboard.insights import trace_levels

    levels = trace_levels(
        [
            {"bpm": 35, "gsr": 40, "step": 0, "ir": 1_500},
            {"bpm": 35, "gsr": 42, "step": 0},
        ]
    )
    assert levels.heart is None
    assert levels.gsr == 41


def test_live_trace_uses_pulse_timing_when_firmware_bpm_jumps():
    import math

    from app.dashboard.insights import trace_levels

    samples = []
    for index in range(250):
        t = index / 25.0
        samples.append({
            "t": t,
            "bpm": 72.0 if t < 4 else 128.0,
            "gsr": 400,
            "ir": 120_000 + 900 * math.sin(2.0 * math.pi * 1.25 * t),
            "step": 0,
        })
    levels = trace_levels(samples)
    assert levels.heart == 75.0 or abs(levels.heart - 75.0) <= 4.0
    assert levels.heart != 128.0
