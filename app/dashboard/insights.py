"""Plain-language result of one guided activity.

The student’s own answer says whether it helped. The result places that
answer next to the heart-rate and GSR change. A change is never described
as proof that the activity caused it, and a lower heart rate does not
override a student who said it did not help. Past insights count only
sessions the student marked as helped.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from typing import Mapping, Optional, Sequence

from app.config import QUALITY
from app.dashboard.readouts import _valid_gsr, window_heart_rate


@dataclass(frozen=True)
class PastHelp:
    """How often the student said one activity helped."""

    activity_id: str
    activity_name: str
    helped_count: int
    tried_count: int


@dataclass(frozen=True)
class SessionInsight:
    """What to show after a session is logged."""

    helped_sentence: str
    heart_sentence: str
    gsr_sentence: str
    steps_sentence: str
    past: tuple
    past_sentence: str
    lines: tuple


@dataclass(frozen=True)
class TraceLevels:
    """Median heart rate and GSR, and a step count, for one window."""

    heart: Optional[float]
    gsr: Optional[float]
    steps: Optional[int]


def help_amount_sentence(helped: Optional[bool], rating: Optional[float]) -> str:
    """How much the student said the activity helped.

    The student's own answer is the result. A missing rating stays out
    of the sentence instead of becoming a made-up score.
    """
    if helped is True:
        lead = "This activity helped."
    elif helped is False:
        lead = "This activity did not help."
    else:
        lead = "This activity helped a little."
    if rating is None:
        return lead
    score = int(round(float(rating) * 10))
    score = max(0, min(10, score))
    return f"{lead} You rated how you feel now as {score} out of 10."


def build_session_insight(
    *,
    activity_name: str,
    activity_id: str,
    helped: Optional[bool],
    heart_before: Optional[float],
    heart_after: Optional[float],
    gsr_before: Optional[float],
    gsr_after: Optional[float],
    comparison_steady: bool,
    history: Sequence,
    activity_names: Mapping[str, str],
    steps_before: Optional[int] = None,
    steps_after: Optional[int] = None,
) -> SessionInsight:
    """Build the post-activity insight from this session and earlier ones."""
    helped_sentence = _result_sentence(
        helped,
        heart_before=heart_before,
        heart_after=heart_after,
        gsr_before=gsr_before,
        gsr_after=gsr_after,
    )
    heart_sentence = _change_sentence(
        "Heart rate",
        heart_before,
        heart_after,
        "bpm",
        missing="Heart rate could not be compared. One of the windows had no steady beat.",
    )
    gsr_sentence = _change_sentence(
        "Skin response",
        gsr_before,
        gsr_after,
        "",
        missing="Skin response could not be compared.",
    )
    past = _past_help(history, activity_names)
    past_sentence = _past_sentence(past, earlier_count=_earlier_count(history))
    steps_sentence = _steps_sentence(steps_before, steps_after)
    lines = _lines(
        activity_id=activity_id,
        activity_name=activity_name,
        helped=helped,
        heart_before=heart_before,
        heart_after=heart_after,
        gsr_before=gsr_before,
        gsr_after=gsr_after,
        comparison_steady=comparison_steady,
        past=past,
    )
    return SessionInsight(
        helped_sentence=helped_sentence,
        heart_sentence=heart_sentence,
        gsr_sentence=gsr_sentence,
        steps_sentence=steps_sentence,
        past=tuple(past),
        past_sentence=past_sentence,
        lines=tuple(lines),
    )


def _helped_sentence(helped: Optional[bool]) -> str:
    if helped is True:
        return "You said this helped."
    if helped is False:
        return "You said this did not help."
    return "You said it helped a little."


def _result_sentence(
    helped: Optional[bool],
    *,
    heart_before: Optional[float],
    heart_after: Optional[float],
    gsr_before: Optional[float],
    gsr_after: Optional[float],
) -> str:
    """One result: the student's answer, then how the readings moved."""
    parts = [_helped_sentence(helped)]
    heart = _shift(heart_before, heart_after)
    if heart is None:
        parts.append("Heart rate could not be compared.")
    elif heart == "same":
        parts.append(f"Heart rate stayed about the same, {_fmt(heart_after)} bpm.")
    elif heart == "lower":
        parts.append(
            "Heart rate was lower at the end, "
            f"from {_fmt(heart_before)} to {_fmt(heart_after)} bpm."
        )
    else:
        parts.append(
            "Heart rate was higher at the end, "
            f"from {_fmt(heart_before)} to {_fmt(heart_after)} bpm."
        )
    if gsr_before is None or gsr_after is None:
        parts.append("Skin response could not be compared.")
    elif _shift(gsr_before, gsr_after) == "same":
        parts.append(f"Skin response stayed about the same, {_fmt(gsr_after)}.")
    else:
        parts.append(
            f"Skin response went from {_fmt(gsr_before)} to {_fmt(gsr_after)}."
        )
    return " ".join(parts)


def _shift(before: Optional[float], after: Optional[float]) -> Optional[str]:
    if before is None or after is None:
        return None
    delta = float(after) - float(before)
    if delta <= -1:
        return "lower"
    if delta >= 1:
        return "higher"
    return "same"


def _change_sentence(
    label: str,
    before: Optional[float],
    after: Optional[float],
    unit: str,
    *,
    missing: str,
) -> str:
    if before is None or after is None:
        return missing
    delta = after - before
    unit_text = f" {unit}" if unit else ""
    if abs(delta) < 0.5:
        return f"{label} stayed about the same, {_fmt(before)}{unit_text}."
    direction = "higher" if delta > 0 else "lower"
    return (
        f"{label} went from {_fmt(before)} to {_fmt(after)}{unit_text}, "
        f"{abs(delta):.0f} {direction}."
    )


def _steps_sentence(before: Optional[int], after: Optional[int]) -> str:
    if before is None and after is None:
        return ""
    if before is None or after is None:
        return "Steps could not be compared."
    delta = int(after) - int(before)
    if delta == 0:
        return f"Steps stayed about the same, {int(before)}."
    direction = "more" if delta > 0 else "fewer"
    return (
        f"Steps went from {int(before)} to {int(after)}, "
        f"{abs(delta)} {direction}."
    )


def _fmt(value: float) -> str:
    rounded = round(float(value), 1)
    if rounded == int(rounded):
        return str(int(rounded))
    return f"{rounded:.1f}"


def _as_bool(value) -> Optional[bool]:
    if value is None or value == "":
        return None
    if value is True or value == 1:
        return True
    if value is False or value == 0:
        return False
    return None


def _field(row, key: str):
    if isinstance(row, Mapping):
        return row.get(key)
    try:
        return row[key]
    except (KeyError, IndexError, TypeError):
        return getattr(row, key, None)


def _past_help(history: Sequence, names: Mapping[str, str]) -> list:
    tried: dict = {}
    helped: dict = {}
    for row in history:
        activity_id = _field(row, "activity_id")
        if not activity_id:
            continue
        tried[activity_id] = tried.get(activity_id, 0) + 1
        if _as_bool(_field(row, "subjective_helped")) is True:
            helped[activity_id] = helped.get(activity_id, 0) + 1
    ranked = [
        PastHelp(
            activity_id=activity_id,
            activity_name=names.get(activity_id, activity_id),
            helped_count=helped.get(activity_id, 0),
            tried_count=count,
        )
        for activity_id, count in tried.items()
        if helped.get(activity_id, 0) > 0
    ]
    ranked.sort(key=lambda item: (-item.helped_count, -item.tried_count, item.activity_name))
    return ranked


def _earlier_count(history: Sequence) -> int:
    return sum(1 for row in history if _field(row, "activity_id"))


def _past_sentence(past: Sequence[PastHelp], *, earlier_count: int) -> str:
    if earlier_count <= 0:
        return "This is your first logged session, so there is no earlier pattern yet."
    if not past:
        return (
            "You have earlier sessions, and you have not yet said "
            "one of them helped."
        )
    return " ".join(
        f"{item.activity_name} helped {item.helped_count} of {item.tried_count} times."
        for item in past
    )


def _lines(
    *,
    activity_id: str,
    activity_name: str,
    helped: Optional[bool],
    heart_before: Optional[float],
    heart_after: Optional[float],
    gsr_before: Optional[float],
    gsr_after: Optional[float],
    comparison_steady: bool,
    past: Sequence[PastHelp],
) -> list:
    lines = [_session_takeaway(
        activity_name=activity_name,
        helped=helped,
        heart=_shift(heart_before, heart_after),
        gsr=_shift(gsr_before, gsr_after),
    )]
    if not comparison_steady:
        lines.append(
            "Wrist movement made this comparison less steady, "
            "so treat the before and after numbers as a rough description."
        )
    matched = next((item for item in past if item.activity_id == activity_id), None)
    if matched is not None and helped is True:
        lines.append(
            f"You have said {matched.activity_name} helped before, "
            f"{matched.helped_count} of {matched.tried_count} times."
        )
    elif past:
        reliable = _most_reliable(past)
        if helped is False:
            lines.append(
                f"You said this one did not help. {_reliable_sentence(reliable)}"
            )
        elif matched is None:
            lines.append(_reliable_sentence(reliable))
    return lines


def _session_takeaway(
    *,
    activity_name: str,
    helped: Optional[bool],
    heart: Optional[str],
    gsr: Optional[str],
) -> str:
    if helped is True:
        lead = f"You said {activity_name} helped."
    elif helped is False:
        lead = f"You said {activity_name} did not help."
    else:
        lead = f"You said {activity_name} helped a little."
    reading = _reading_clause(heart, gsr)
    if not reading:
        return lead
    return f"{lead} {reading}"


def _reading_clause(heart: Optional[str], gsr: Optional[str]) -> str:
    bits = []
    if heart == "higher":
        bits.append(
            "Heart rate was higher at the end than just before you started"
        )
    elif heart == "lower":
        bits.append(
            "Heart rate was lower at the end than just before you started"
        )
    elif heart == "same":
        bits.append("Heart rate stayed about the same")
    if gsr == "higher":
        bits.append("skin response was higher")
    elif gsr == "lower":
        bits.append("skin response was lower")
    elif gsr == "same":
        bits.append("skin response stayed about the same")
    if not bits:
        return ""
    if len(bits) == 1:
        return bits[0] + "."
    return bits[0] + ", and " + bits[1] + "."


def _most_reliable(past: Sequence[PastHelp]) -> PastHelp:
    return sorted(
        past,
        key=lambda item: (
            -(item.helped_count / item.tried_count),
            -item.helped_count,
            item.activity_name,
        ),
    )[0]


def _reliable_sentence(item: PastHelp) -> str:
    if item.helped_count == item.tried_count:
        if item.tried_count == 1:
            return f"{item.activity_name} helped the one time you tried it."
        if item.tried_count == 2:
            return f"{item.activity_name} helped both times you tried it."
        return (
            f"{item.activity_name} helped all {item.tried_count} times "
            "you tried it."
        )
    return (
        f"{item.activity_name} helped {item.helped_count} of "
        f"{item.tried_count} times."
    )


def trace_levels(
    samples: Sequence,
    *,
    bpm_min: float = QUALITY["bpm_min"],
    bpm_max: float = QUALITY["bpm_max"],
) -> TraceLevels:
    """Heart rate and GSR, plus steps, for samples from one window.

    Heart rate comes from the infrared pulse when that waveform is
    present. A firmware BPM of 0, a blank, a value under 45, or a beat
    while the optical sensor is off the skin is left out. A GSR rail,
    including zero, is left out because that is a pad that is not reading.
    Steps are the count of steps in the window, not a running total.
    """
    rows = []
    conductances = []
    steps = 0
    saw_sample = False
    for row in samples or ():
        saw_sample = True
        rows.append({
            "t": _field(row, "t"),
            "bpm": _field(row, "bpm"),
            "ir": _field(row, "ir"),
            "gsr": _field(row, "gsr"),
            "step": _field(row, "step"),
        })
        gsr = _valid_gsr(_field(row, "gsr"))
        if gsr is not None:
            conductances.append(gsr)
        step = _valid_step(_field(row, "step"))
        if step > 0:
            steps += step
    if not saw_sample:
        return TraceLevels(heart=None, gsr=None, steps=None)
    return TraceLevels(
        heart=window_heart_rate(
            rows, bpm_min=bpm_min, bpm_max=bpm_max, firmware="median"
        ),
        gsr=None if not conductances else float(statistics.median(conductances)),
        steps=steps,
    )


def _valid_step(value) -> int:
    number = _finite(value)
    if number is None:
        return 0
    return int(number)


def _finite(value) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number
