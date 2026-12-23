"""Heart-rate and steps panels for the live dashboard.

Pure view models plus the HTML they render. Streamlit only mounts the
HTML; the rules live here so they can be tested without a browser.

A firmware BPM of 0 means no beat was found. It is left out of the
displayed heart rate, the same way a blank or non-finite value is.
When the infrared stream actually pulses, the screen uses the median
beat interval from that pulse, timed by the wearable clock when that
clock is present, and only when a frequency check or a repeating-period
check agrees. If Bluetooth drops samples and the device clock does not
skip the missing time, that clock is stretched onto the host window
before the beats are timed. A slightly uneven beat can still publish
when the peak intervals stay near one rate. If beat peaks are missing,
a steady repeating period can still publish the rate when the frequency
check agrees or lands on twice that period, and only when the peak
intervals do not point at a different rate.
The firmware BPM can jump by tens of beats after one missed or doubled
crossing, and a nearly still wrist can still carry a firmware number
near 130. A flat infrared level, as in the simulator, still uses the
BPM field. The number on screen is an unvalidated wrist estimate, not
a medical heart rate. Step counts are approximate accelerometer edges,
not a sport-tracker total.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from typing import Optional, Sequence

import numpy as np
from scipy.signal import butter, correlate, filtfilt, find_peaks, welch

from app.config import ACTIVITIES, QUALITY
from app.dashboard.activity_tracker import format_duration
from app.dashboard.suggestions import band_need, suggest_activity
from app.processing.movement import DataStatus, MovementState

# The screen publishes one finished block, then holds it. Samples keep
# arriving in the background, but they stay off the page until this
# block closes. The firmware will report a beat down to 30 bpm, and a
# sensor that is not on skin often lands just above that, around 35.
# A school display treats anything under 45 as no beat. On-skin infrared
# in the bench capture sits near 90,000–130,000 counts; below 50,000 the
# optical sensor is not on skin, so that beat is left out too.
_DISPLAY_SECONDS = 10.0
_HEART_SECONDS = 20.0
_SKIN_SECONDS = 10.0
_DISPLAY_BPM_MIN = 45.0
_IR_ON_SKIN_MIN = 50_000
# Simulator infrared is a constant count. A real wrist always jitters,
# even when the pulse is too weak to trust, so only a flat line uses
# the BPM field.
_IR_FLAT_SPAN = 2.0
_PULSE_BPM_MAX = 180.0
_PULSE_MIN_INTERVALS = 5
# Wrist PPG often adds a second bump after the systolic peak. Those
# extra intervals are dropped; half the intervals still have to remain.
_PULSE_MIN_KEPT_FRACTION = 0.5
_PULSE_MIN_SECONDS = 6.0
_PULSE_FS = 25.0
_PULSE_BAND_LO_HZ = 0.7
_PULSE_BAND_HI_HZ = 3.5
_PULSE_REFRACTORY_SECONDS = 0.35
# A still wrist stays well under 0.08 s. During an activity the same
# pulse can jitter to about 0.10 s and still keep a median near 60 bpm.
_PULSE_IBI_MAD_MAX = 0.11
# Welch bins on a 20-second window are 7.5 bpm apart, and a 25 Hz beat
# interval can land one step away from the peak. 10 bpm covers that.
# A sitting pulse can also split the spectrum, so a thin peak still
# counts when the beat interval and the repeating period agree.
_PULSE_SPECTRAL_SHARE = 0.10
_PULSE_AGREE_BPM = 10.0
_PULSE_REPEAT_AGREE_BPM = 8.0
_PULSE_REPEAT_PEAK = 0.20
# A sitting wrist pulse on this sensor can land near 27 counts after
# the bandpass. A live Bluetooth pulse during an activity can sit near
# 19 while the beat checks still agree. Noise that invents a beat sits
# nearer 15, so 18 keeps the noise out and still accepts the weaker
# real pulse.
_PULSE_MIN_AC = 18.0
# During an activity the same wrist pulse can fall to about 15 counts.
# That is also where invented noise sits, so a weaker window is used
# only when the beat stays near the rate already on screen.
_PULSE_WEAK_AC = 15.0
_PULSE_NEAR_BPM = 12.0
# A healthy Bluetooth window keeps device time within a few percent of
# the host window. Dropped samples can leave the device clock near 0.67
# of the host span while each step is still 40 ms.
_PULSE_CLOCK_RATIO_MIN = 0.96
_DISPLAY_HOLD_SECONDS = 4.0
_USE_BPM_FIELD = object()

_MOVEMENT_LABELS = {
    MovementState.LOW_MOVEMENT: "Low movement",
    MovementState.BRIEF_MOVEMENT: "Brief movement",
    MovementState.SUSTAINED_ACTIVITY: "Sustained activity",
    MovementState.UNKNOWN: "Assessing",
}
_SENSOR_LABELS = {
    DataStatus.OK: "Live",
    DataStatus.STALE: "Stale",
    DataStatus.MISSING: "No data",
}


@dataclass(frozen=True)
class HeartRateReadout:
    """Valid beats in one recent window. ``current_bpm`` is None when none qualify."""

    current_bpm: Optional[float]
    min_bpm: Optional[float]
    max_bpm: Optional[float]
    valid_count: int
    sample_count: int
    series: tuple  # oldest-first (time_ms, bpm) of valid beats only

    @property
    def coverage(self) -> Optional[float]:
        if self.sample_count == 0:
            return None
        return self.valid_count / self.sample_count


@dataclass(frozen=True)
class StepsReadout:
    """Step count, recent pace, and the study-session timer."""

    steps: int
    steps_last_minute: int
    movement_label: str
    session_label: str
    session_seconds: Optional[float]
    progress: Optional[float]
    sensor_label: str
    sensor_ok: bool
    reminder: bool


def heart_rate_readout(
    rows: Sequence[dict],
    *,
    bpm_min: float = QUALITY["bpm_min"],
    bpm_max: float = QUALITY["bpm_max"],
) -> HeartRateReadout:
    """Build a heart-rate view from live rows (any order).

    Each row needs ``bpm`` and, when present, ``time_ms``. Zero, blank,
    non-finite, and out-of-range values are samples without a beat.
    """
    valid = []
    sample_count = 0
    for index, row in enumerate(rows or ()):
        sample_count += 1
        bpm = _valid_bpm(row.get("bpm"), bpm_min=bpm_min, bpm_max=bpm_max)
        if bpm is None:
            continue
        valid.append((_time_ms(row.get("time_ms"), index), index, bpm))

    if not valid:
        return HeartRateReadout(
            current_bpm=None,
            min_bpm=None,
            max_bpm=None,
            valid_count=0,
            sample_count=sample_count,
            series=(),
        )

    ordered = sorted(valid, key=lambda item: (item[0], item[1]))
    values = [item[2] for item in ordered]
    return HeartRateReadout(
        current_bpm=ordered[-1][2],
        min_bpm=min(values),
        max_bpm=max(values),
        valid_count=len(ordered),
        sample_count=sample_count,
        series=tuple((item[0], item[2]) for item in ordered),
    )


def steps_readout(summary) -> StepsReadout:
    """Build the steps panel from an :class:`ActivitySummary`-like object.

    The study-session bar advances only while sensor data is live. A
    stale or missing stream pauses it instead of looking like stillness.
    """
    sensor_ok = summary.data_status is DataStatus.OK
    session = summary.sedentary_seconds
    warn = float(summary.warn_seconds or 0.0)
    if sensor_ok and session is not None and warn > 0:
        progress = min(1.0, max(0.0, float(session) / warn))
    else:
        progress = None
    return StepsReadout(
        steps=int(summary.steps),
        steps_last_minute=int(summary.steps_last_minute),
        movement_label=_MOVEMENT_LABELS.get(summary.movement_state, "Assessing"),
        session_label="—" if session is None else format_duration(session),
        session_seconds=None if session is None else float(session),
        progress=progress,
        sensor_label=_SENSOR_LABELS.get(summary.data_status, "No data"),
        sensor_ok=sensor_ok,
        reminder=bool(summary.reminder_fired),
    )


@dataclass(frozen=True)
class TrendPoint:
    """One finished block. None means that block had no samples."""

    bpm: Optional[float]
    gsr: Optional[float]
    steps: Optional[int]


@dataclass(frozen=True)
class TenSecondTrends:
    """Latest finished 10-second block, plus the older blocks behind it."""

    bpm: Optional[float]
    gsr: Optional[float]
    steps: Optional[int]
    points: tuple


def ten_second_trends(
    samples: Sequence[dict],
    now: float,
    *,
    window: float = _DISPLAY_SECONDS,
    history: float = 120.0,
    bpm_min: float = QUALITY["bpm_min"],
    bpm_max: float = QUALITY["bpm_max"],
) -> TenSecondTrends:
    """Average heart rate and GSR for each finished block, and sum steps.

    ``samples`` are oldest or newest; each needs ``t`` (seconds), ``bpm``,
    ``gsr``, and ``step`` (steps counted on that sample, not a running
    total). A firmware BPM of 0 is left out, and so is a beat that is too
    low to be a pulse on this sensor or that arrived while infrared shows
    the sensor is off the skin. The open block is not drawn: the numbers
    stay on the previous average until the next 10 seconds have elapsed.
    A block with no samples stays empty instead of becoming zero.
    """
    period = float(window) if float(window) > 0 else _DISPLAY_SECONDS
    ordered = sorted(samples or (), key=lambda row: _sample_time(row))
    boundary = math.floor(float(now) / period) * period
    count = max(1, int(round(float(history) / period)))
    points = []
    for index in range(count):
        end = boundary - (count - 1 - index) * period
        start = end - period
        chunk = [
            row for row in ordered
            if start <= _sample_time(row) < end
        ]
        points.append(_bucket(chunk, bpm_min=bpm_min, bpm_max=bpm_max))
    latest = points[-1]
    return TenSecondTrends(
        bpm=latest.bpm,
        gsr=latest.gsr,
        steps=latest.steps,
        points=tuple(points),
    )


def clicked_window_average(
    samples: Sequence[dict],
    started_at: float,
    now: float,
    window: float = 10.0,
    *,
    bpm_min: float = QUALITY["bpm_min"],
    bpm_max: float = QUALITY["bpm_max"],
) -> Optional[TrendPoint]:
    """Average heart rate and skin response for the 10 seconds after a click.

    Returns None while that window is still open. Samples before the
    click, and samples after the window, are left out. A window with no
    usable samples stays blank instead of becoming zero.
    """
    start = float(started_at)
    span = float(window) if float(window) > 0 else _DISPLAY_SECONDS
    if float(now) < start + span:
        return None
    chunk = [
        row for row in (samples or ())
        if start <= _sample_time(row) < start + span
    ]
    return _bucket(chunk, bpm_min=bpm_min, bpm_max=bpm_max)


def held_measure(current, previous):
    """Keep the last usable measure when the new window has none."""
    return previous if current is None else current


def skin_contact_state(
    samples: Sequence[dict],
    now: float,
    lookback: float = 2.0,
) -> Optional[bool]:
    """Whether the latest skin samples show pad contact.

    True means at least one recent count is a usable skin reading.
    False means recent samples arrived and every one is a rail or
    missing pad. None means no recent samples, so contact is unknown.
    """
    end = float(now)
    start = end - float(lookback)
    recent = [
        row for row in (samples or ())
        if start <= _sample_time(row) <= end
    ]
    if not recent:
        return None
    if any(_valid_gsr(row.get("gsr")) is not None for row in recent):
        return True
    return False


def held_skin_measure(previous, samples: Sequence[dict], now: float):
    """Drop a held skin reading once the pads are no longer in contact."""
    if skin_contact_state(samples, now) is False:
        return None
    return previous


def _on_skin_ir(value) -> Optional[bool]:
    """True when infrared shows the optical sensor is on skin."""
    level = _finite_ir(value)
    if level is None:
        return None
    return level >= _IR_ON_SKIN_MIN


def heart_contact_state(
    samples: Sequence[dict],
    now: float,
    lookback: float = 2.0,
) -> Optional[bool]:
    """Whether the latest infrared samples show wrist contact.

    True means at least one recent count is on skin. False means recent
    samples arrived and every infrared level is below the on-skin floor.
    None means no recent infrared, so contact is unknown.
    """
    end = float(now)
    start = end - float(lookback)
    recent = [
        row for row in (samples or ())
        if start <= _sample_time(row) <= end
    ]
    flags = [_on_skin_ir(row.get("ir")) for row in recent]
    known = [flag for flag in flags if flag is not None]
    if not known:
        return None
    if any(known):
        return True
    return False


def held_heart_measure(previous, samples: Sequence[dict], now: float):
    """Drop a held heart rate once the wrist sensor is no longer on skin."""
    if heart_contact_state(samples, now) is False:
        return None
    return previous


def held_activity_measure(previous, current):
    """Keep the measure already on screen while an activity is running.

    The first usable value is kept when the card is still empty. Later
    live values do not replace it.
    """
    return previous if previous is not None else current


def reading_after_click(
    samples: Sequence[dict],
    started_at: float,
    now: float,
    window: float,
    field: str,
    previous=None,
    *,
    bpm_min: float = QUALITY["bpm_min"],
    bpm_max: float = QUALITY["bpm_max"],
):
    """Finished click reading, or the last usable measure if this window has none.

    The click window is tried first. If that window has no usable heart
    rate or skin response, the latest live window is tried, then the
    previous reading is kept so the card does not go blank.
    """
    average = clicked_window_average(
        samples,
        started_at,
        now,
        window=window,
        bpm_min=bpm_min,
        bpm_max=bpm_max,
    )
    value = None if average is None else getattr(average, field)
    if field == "gsr" and skin_contact_state(samples, now) is False:
        return None
    if field == "bpm" and heart_contact_state(samples, now) is False:
        return None
    if value is None:
        rolled = live_rolling_average(
            samples,
            now,
            window=window,
            bpm_min=bpm_min,
            bpm_max=bpm_max,
        )
        value = getattr(rolled, field)
    if field == "gsr" and skin_contact_state(samples, now) is False:
        return None
    if field == "bpm" and heart_contact_state(samples, now) is False:
        return None
    return held_measure(value, previous)


def finish_click_measure(
    samples: Sequence[dict],
    started_at: float,
    now: float,
    window: float,
    field: str,
    previous=None,
    *,
    bpm_min: float = QUALITY["bpm_min"],
    bpm_max: float = QUALITY["bpm_max"],
):
    """Settle a click window on a number, keep looking, or stop.

    Returns ``(value, waiting)``. ``waiting`` is the seconds left while
    the first window is open, then while one extra window is still
    looking for a usable number. A usable number, or the last usable
    measure, settles the card. After the extra look the card stops
    waiting so it cannot sit on ``0s left``.
    """
    start = float(started_at)
    span = float(window) if float(window) > 0 else _DISPLAY_SECONDS
    elapsed = float(now) - start
    left = span - elapsed
    if left > 0:
        return previous, left
    value = reading_after_click(
        samples,
        start,
        now,
        span,
        field,
        previous=previous,
        bpm_min=bpm_min,
        bpm_max=bpm_max,
    )
    if field == "gsr" and skin_contact_state(samples, now) is False:
        return None, None
    if field == "bpm" and heart_contact_state(samples, now) is False:
        return None, None
    if value is None:
        extra_left = (span + span) - elapsed
        if extra_left > 0:
            return None, extra_left
        return None, None
    return value, None


def live_rolling_average(
    samples: Sequence[dict],
    now: float,
    window: float = 10.0,
    *,
    bpm_min: float = QUALITY["bpm_min"],
    bpm_max: float = QUALITY["bpm_max"],
    near_bpm: Optional[float] = None,
) -> TrendPoint:
    """Average heart rate and skin response over the latest live window.

    Used while an activity is running, so the cards can update without a
    click. Samples older than the window are left out. A window with no
    usable beat stays blank instead of becoming zero.
    """
    span = float(window) if float(window) > 0 else _DISPLAY_SECONDS
    end = float(now)
    start = end - span
    chunk = [
        row for row in (samples or ())
        if start <= _sample_time(row) <= end
    ]
    return _bucket(chunk, bpm_min=bpm_min, bpm_max=bpm_max, near_bpm=near_bpm)


def held_display_bpm(
    current: Optional[float],
    previous: Optional[float],
    previous_at: Optional[float],
    now: float,
    hold: float = _DISPLAY_HOLD_SECONDS,
) -> Optional[float]:
    """Keep the last pulse reading through a short blank gap.

    A missing beat stays blank once the hold expires. The hold does not
    invent a first reading.
    """
    if current is not None:
        return float(current)
    if previous is None or previous_at is None:
        return None
    if float(now) - float(previous_at) <= float(hold):
        return float(previous)
    return None


def live_step_count(activity) -> Optional[int]:
    """Running step total while the sensor stream is live.

    Missing or stale data stays blank. A live stream with no steps yet
    is zero, not blank.
    """
    if activity is None or activity.data_status is not DataStatus.OK:
        return None
    return int(activity.steps)


def live_sitting_seconds(activity) -> Optional[float]:
    """Seconds at the same place while the sensor stream is live.

    Unknown or missing data stays blank. The timer resets after
    confirmed walking, so a live zero means a new stretch has started.
    """
    if activity is None or activity.data_status is not DataStatus.OK:
        return None
    if activity.sedentary_seconds is None:
        return None
    return float(activity.sedentary_seconds)


# Resting-rate bands for the plain-language label on the heart card.
# 60-100 bpm is the usual adult resting range. This is a rough
# wellbeing guide for a finished reading, not a diagnosis.
_HR_LOW_MAX = 60.0
_HR_HIGH_MIN = 100.0

_ACTIVITY_BY_ID = {item["id"]: item for item in ACTIVITIES}

_BAND_LABEL = {"low": "Low", "normal": "Normal", "high": "High"}
_BAND_CSS = {"low": "mm-band-low", "normal": "mm-band-normal", "high": "mm-band-high"}


def heart_rate_band(bpm: Optional[float]) -> Optional[str]:
    """Plain-language band for a finished reading: low, normal, or high.

    A missing reading stays None so the card never claims a band it
    does not have.
    """
    if bpm is None:
        return None
    value = float(bpm)
    if value < _HR_LOW_MAX:
        return "low"
    if value > _HR_HIGH_MIN:
        return "high"
    return "normal"


def heart_rate_suggested_activity(
    bpm: Optional[float], *, counts: Optional[dict] = None
) -> Optional[str]:
    """Catalogue id of the activity for a high or low reading, else None.

    A normal or missing reading suggests nothing; the id is what the
    dashboard's button hands to the session picker. ``counts`` says how
    often each activity has been started, so a fresh activity is offered
    before one already tried (see app.dashboard.suggestions).
    """
    need = band_need("heart", heart_rate_band(bpm))
    if need is None:
        return None
    return suggest_activity(need, counts)


def heart_rate_suggestion(
    bpm: Optional[float], *, counts: Optional[dict] = None
) -> Optional[str]:
    """Sentence naming the activity for a high or low reading, else None.

    A normal reading gets no suggestion; a high reading gets a calming
    activity and a low reading gets a gentle seated lift. Which activity
    that is follows the same least-used rotation the id uses.
    """
    band = heart_rate_band(bpm)
    activity_id = heart_rate_suggested_activity(bpm, counts=counts)
    if activity_id is None:
        return None
    item = _ACTIVITY_BY_ID[activity_id]
    if band == "high":
        return (
            f"Your heart rate is high. Try {item['name']} for "
            f"{_minutes(item['default_duration_seconds'])}."
        )
    return (
        f"Your heart rate is low. Try {item['name']} to "
        "gently get moving."
    )


def _minutes(seconds: float) -> str:
    """Whole-minute phrase for a suggestion, e.g. '2 minutes'."""
    total = int(round(float(seconds)))
    if total % 60 == 0 and total >= 60:
        count = total // 60
        return f"{count} minute" if count == 1 else f"{count} minutes"
    return format_duration(total)


# Skin-response band for the label on the card. The wearable reports
# uncalibrated 12-bit ADC counts (0-4095, docs/FEATURES.md), not
# microsiemens, so this line is a provisional display guide rather than
# a clinical threshold. Resting readings sit near 400-900 counts, and a
# pad at either rail is already left blank as "no contact".
_GSR_HIGH_MIN = 1000.0


def gsr_band(gsr: Optional[float]) -> Optional[str]:
    """Plain-language band for a finished skin response: normal or high.

    A missing reading stays None. Low counts mean the pad is off skin
    and are already blank, so only a high level needs a label.
    """
    if gsr is None:
        return None
    return "high" if float(gsr) >= _GSR_HIGH_MIN else "normal"


# The pads see more sweat when the body is aroused, so a high reading
# gets a calming activity under the relaxation need. That is the need
# the session picker shows for the default feeling, and the same
# least-used rotation the heart card uses picks which activity it is.


def gsr_suggested_activity(
    gsr: Optional[float], *, counts: Optional[dict] = None
) -> Optional[str]:
    """Catalogue id of the activity for a high skin response, else None.

    A normal reading suggests nothing; the id is what the dashboard's
    button hands to the session picker. ``counts`` rotates the choice to
    an activity the student has not started yet.
    """
    need = band_need("gsr", gsr_band(gsr))
    if need is None:
        return None
    return suggest_activity(need, counts)


def gsr_suggestion(
    gsr: Optional[float], *, counts: Optional[dict] = None
) -> Optional[str]:
    """Sentence naming the activity for a high skin response, else None."""
    activity_id = gsr_suggested_activity(gsr, counts=counts)
    if activity_id is None:
        return None
    item = _ACTIVITY_BY_ID[activity_id]
    return (
        f"Your skin response is high. Try {item['name']} for "
        f"{_minutes(item['default_duration_seconds'])}."
    )


def render_trend_graphs(
    trends: Optional[TenSecondTrends],
    *,
    steps: Optional[int] = None,
    sitting_seconds: Optional[float] = None,
    heart_waiting: Optional[float] = None,
    skin_waiting: Optional[float] = None,
    heart_ready: Optional[bool] = None,
    skin_ready: Optional[bool] = None,
    monitoring: bool = False,
    skin_contact: Optional[bool] = None,
    heart_contact: Optional[bool] = None,
    counts: Optional[dict] = None,
) -> str:
    """Heart rate and skin response after a click, plus walked steps and sitting time."""
    if heart_ready is None:
        heart_ready = trends is not None
    if skin_ready is None:
        skin_ready = trends is not None
    if monitoring:
        heart_waiting = None
        skin_waiting = None
        if trends is not None and trends.bpm is not None:
            heart_ready = True
        if trends is not None and trends.gsr is not None:
            skin_ready = True
    heart_value = None if trends is None else trends.bpm
    skin_value = None if trends is None else trends.gsr
    if heart_contact is False:
        heart_ready = False
        heart_value = None
    if skin_contact is False:
        skin_ready = False
        skin_value = None
    heart_count = _waiting_count(heart_waiting)
    skin_count = _waiting_count(skin_waiting)
    heart_shown = (
        heart_count is None
        and heart_contact is not False
        and heart_ready
        and heart_value is not None
    )
    heart_band = heart_rate_band(heart_value) if heart_shown else None
    heart_suggestion = (
        heart_rate_suggestion(heart_value, counts=counts) if heart_shown else None
    )
    heart_display = (
        heart_count if heart_count is not None else (
            "No contact" if heart_contact is False else (
                "—" if not heart_ready or heart_value is None else format_bpm(heart_value)
            )
        )
    )
    heart_detail = (
        "Wrist sensor is not reading."
        if heart_contact is False and heart_count is None
        else _reading_detail(
            heart_ready,
            heart_waiting,
            monitoring=monitoring,
            seconds=_HEART_SECONDS,
        )
    )
    skin_display = (
        skin_count if skin_count is not None else (
            "No contact" if skin_contact is False else (
                "—" if not skin_ready or skin_value is None else _format_gsr(skin_value)
            )
        )
    )
    skin_shown = (
        skin_count is None
        and skin_contact is not False
        and skin_ready
        and skin_value is not None
    )
    skin_band = gsr_band(skin_value) if skin_shown else None
    skin_suggestion = (
        gsr_suggestion(skin_value, counts=counts) if skin_shown else None
    )
    skin_unit = (
        "s"
        if skin_count is not None
        else ("" if skin_contact is False else "ADC")
    )
    skin_detail = (
        "Finger pads are not reading."
        if skin_contact is False and skin_count is None
        else _reading_detail(
            skin_ready,
            skin_waiting,
            monitoring=monitoring,
            seconds=_SKIN_SECONDS,
        )
    )
    return (
        "<div class=\"mm-boards mm-trends\">"
        + _reading_card(
            "Heart rate",
            "mm-hr",
            heart_display,
            "s" if heart_count is not None else ("" if heart_contact is False else "bpm"),
            heart_detail,
            "Wrist estimate from the last usable reading.",
            badge=(
                None
                if heart_band is None
                else (_BAND_LABEL[heart_band], _BAND_CSS[heart_band])
            ),
            extra=(
                ""
                if heart_suggestion is None
                else f"<p class=\"mm-suggest\">{heart_suggestion}</p>"
            ),
        )
        + _reading_card(
            "Skin response",
            "mm-gsr",
            skin_display,
            skin_unit,
            skin_detail,
            "Uncalibrated ADC count from the last usable reading.",
            badge=(
                None
                if skin_band is None
                else (_BAND_LABEL[skin_band], _BAND_CSS[skin_band])
            ),
            extra=(
                ""
                if skin_suggestion is None
                else f"<p class=\"mm-suggest\">{skin_suggestion}</p>"
            ),
        )
        + _steps_count_card(steps, sitting_seconds)
        + _CARD_STYLE
        + _TREND_STYLE
        + "</div>"
    )


def _waiting_count(waiting: Optional[float]) -> Optional[str]:
    """Seconds left on a click window. None means that card is not measuring."""
    if waiting is None:
        return None
    return str(max(0, int(round(float(waiting)))))


def _reading_detail(
    ready: bool,
    waiting: Optional[float],
    *,
    monitoring: bool = False,
    seconds: float = _DISPLAY_SECONDS,
) -> str:
    if monitoring:
        return "Live during this activity."
    if waiting is not None:
        left = _waiting_count(waiting)
        return f"Measuring... {left}s left"
    span = int(round(float(seconds)))
    if ready:
        return f"{span}-second average"
    return f"Click the button, then wait {span} seconds."


def _reading_card(title, css, value, unit, detail, note, *, badge=None, extra="") -> str:
    badge_html = (
        ""
        if badge is None
        else f"<span class=\"mm-badge {badge[1]}\">{badge[0]}</span>"
    )
    return (
        f"<section class=\"mm-card {css}\">"
        f"<header><span class=\"mm-kicker\">{title}</span>{badge_html}</header>"
        f"<div class=\"mm-value\"><span class=\"mm-num\">{value}</span>"
        f"<span class=\"mm-unit\">{unit}</span></div>"
        f"<p class=\"mm-sub\">{detail}</p>"
        f"{extra}"
        f"<p class=\"mm-note\">{note}</p>"
        "</section>"
    )


def _steps_count_card(
    steps: Optional[int],
    sitting_seconds: Optional[float] = None,
) -> str:
    walked = "—" if steps is None else str(int(steps))
    sitting = "—" if sitting_seconds is None else format_duration(sitting_seconds)
    return (
        "<section class=\"mm-card mm-steps\">"
        "<header><span class=\"mm-kicker\">Steps</span></header>"
        f"<div class=\"mm-value\"><span class=\"mm-num\">{walked}</span>"
        "<span class=\"mm-unit\">walked</span></div>"
        "<div class=\"mm-value mm-sit\">"
        f"<span class=\"mm-num\">{sitting}</span>"
        "<span class=\"mm-unit\">sitting at the same place</span></div>"
        "</section>"
    )


def _sample_time(row: dict) -> float:
    try:
        stamped = float(row.get("t"))
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(stamped):
        return 0.0
    return stamped


def _device_time(row: dict) -> Optional[float]:
    """Wearable sample clock in seconds. None when the row has no clock."""
    raw = row.get("time_ms") if isinstance(row, dict) else None
    if raw is None or raw == "":
        return None
    try:
        stamped = float(raw) / 1000.0
    except (TypeError, ValueError):
        return None
    if not math.isfinite(stamped):
        return None
    return stamped


def _pulse_series(chunk: Sequence[dict]):
    """On-skin infrared timed by the device clock when that clock is usable."""
    host = []
    device = []
    device_ok = True
    for row in chunk or ():
        ir = _finite_ir(row.get("ir") if isinstance(row, dict) else None)
        if ir is None or ir < _IR_ON_SKIN_MIN:
            continue
        host.append((_sample_time(row), ir))
        stamped = _device_time(row)
        if stamped is None:
            device_ok = False
        else:
            device.append((stamped, ir))
    host.sort(key=lambda item: item[0])
    if not device_ok or len(device) != len(host):
        return host
    device.sort(key=lambda item: item[0])
    gaps = [device[index][0] - device[index - 1][0] for index in range(1, len(device))]
    if not gaps or min(gaps) < 0.0 or max(gaps) > 0.45:
        return host
    host_span = host[-1][0] - host[0][0]
    device_span = device[-1][0] - device[0][0]
    if (
        host_span > 0.0
        and device_span > 0.0
        and device_span < (_PULSE_CLOCK_RATIO_MIN * host_span)
    ):
        # The wearable clock counted received samples, not elapsed time.
        # Stretch it onto the host window so the beat interval stays in
        # real seconds.
        scale = host_span / device_span
        origin = device[0][0]
        device = [(origin + (stamp - origin) * scale, ir) for stamp, ir in device]
    return device


def _valid_gsr(value) -> Optional[float]:
    """A skin-response count the screen may average.

    The wearable reports a disconnected or saturated pad as an ADC rail.
    Those counts stay blank. They are not shown as zero.
    """
    if value is None or value == "":
        return None
    try:
        gsr = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(gsr):
        return None
    margin = float(QUALITY["gsr_rail_margin"])
    if gsr <= float(QUALITY["gsr_adc_min"]) + margin:
        return None
    if gsr >= float(QUALITY["gsr_adc_max"]) - margin:
        return None
    return gsr


def _bucket(
    chunk: Sequence[dict],
    *,
    bpm_min: float,
    bpm_max: float,
    near_bpm: Optional[float] = None,
) -> TrendPoint:
    if not chunk:
        return TrendPoint(None, None, None)
    conductances = []
    steps = 0
    for row in chunk:
        gsr = _valid_gsr(row.get("gsr"))
        if gsr is not None:
            conductances.append(gsr)
        try:
            step = int(row.get("step") or 0)
        except (TypeError, ValueError):
            step = 0
        if step > 0:
            steps += step
    return TrendPoint(
        window_heart_rate(chunk, bpm_min=bpm_min, bpm_max=bpm_max, near_bpm=near_bpm),
        None if not conductances else float(statistics.mean(conductances)),
        steps,
    )


def window_heart_rate(
    chunk: Sequence[dict],
    *,
    bpm_min: float = QUALITY["bpm_min"],
    bpm_max: float = QUALITY["bpm_max"],
    firmware: str = "mean",
    near_bpm: Optional[float] = None,
) -> Optional[float]:
    """Heart rate for one window: pulse timing, or the BPM field if IR is flat.

    A real wrist waveform never falls back to the firmware BPM. That
    number can sit near 130 while the infrared pulse is missing, which
    is what made the card jump. Missing or inconsistent beats stay blank.
    """
    beats = []
    for row in chunk or ():
        bpm = accepted_bpm(
            row.get("bpm") if isinstance(row, dict) else None,
            ir=row.get("ir") if isinstance(row, dict) else None,
            bpm_min=bpm_min,
            bpm_max=bpm_max,
        )
        if bpm is None and not isinstance(row, dict):
            bpm = accepted_bpm(
                getattr(row, "bpm", None),
                ir=getattr(row, "ir", None),
                bpm_min=bpm_min,
                bpm_max=bpm_max,
            )
        if bpm is not None:
            beats.append(bpm)
    pulse = _pulse_bpm(chunk, near_bpm=near_bpm)
    if pulse is _USE_BPM_FIELD:
        if not beats:
            return None
        if firmware == "median":
            return float(statistics.median(beats))
        return float(statistics.mean(beats))
    return pulse


def _pulse_bpm(chunk: Sequence[dict], near_bpm: Optional[float] = None):
    """Median pulse rate from infrared, or a flag to use the BPM field.

    Heart rate is 60 divided by the median interval between systolic
    peaks, after a 0.7-3.5 Hz bandpass. The wearable sample clock is
    used when it is present, because Bluetooth delivery bunches the
    host receive time and warps the beat interval. A frequency check
    or a repeating-period check must agree. Intervals far from the
    median are dropped so a dicrotic notch or a motion spike cannot
    double the rate. A consistent beat interval can still publish when
    the frequency check and the repeating period have locked onto a
    different rate, as long as the peak-interval median agrees with
    that beat. When peak timing is missing, the frequency check and
    the repeating-period check can still publish the rate if they
    agree with each other and the peak-interval median does not point
    elsewhere. A steady repeating period can also publish the rate
    when the frequency peak doubles. Returns ``_USE_BPM_FIELD``
    when infrared is missing or flat. Returns None when a waveform is
    present but too few consistent beats remain.
    """
    series = _pulse_series(chunk)
    if len(series) < 8:
        return _USE_BPM_FIELD
    levels = [ir for _, ir in series]
    if max(levels) - min(levels) <= _IR_FLAT_SPAN:
        return _USE_BPM_FIELD

    times = np.array([item[0] for item in series], dtype=float)
    raw = np.array(levels, dtype=float)
    if float(times[-1] - times[0]) < _PULSE_MIN_SECONDS:
        return None
    grid, wave = _resample_pulse(times, raw)
    if wave is None:
        return None
    filtered = _bandpass_pulse(wave, _PULSE_FS)
    if filtered is None:
        return None
    ac = float(np.percentile(filtered, 90) - np.percentile(filtered, 10))
    weak = ac < _PULSE_MIN_AC
    if ac < _PULSE_WEAK_AC or (weak and near_bpm is None):
        return None

    timed = _ibi_heart_rate(filtered, _PULSE_FS)
    spectral, share = _spectral_heart_rate(filtered, _PULSE_FS)
    repeated, peak = _repeat_heart_rate(filtered, _PULSE_FS)
    peak_median = _peak_median_bpm(filtered, _PULSE_FS)
    if timed is not None and _DISPLAY_BPM_MIN <= timed <= _PULSE_BPM_MAX:
        if (
            spectral is not None
            and share >= _PULSE_SPECTRAL_SHARE
            and abs(timed - spectral) <= _PULSE_AGREE_BPM
        ):
            rate = float(timed)
            if weak and abs(rate - float(near_bpm)) > _PULSE_NEAR_BPM:
                return None
            return rate
        if (
            repeated is not None
            and peak >= _PULSE_REPEAT_PEAK
            and abs(timed - repeated) <= _PULSE_REPEAT_AGREE_BPM
        ):
            rate = float(timed)
            if weak and abs(rate - float(near_bpm)) > _PULSE_NEAR_BPM:
                return None
            return rate
        if (
            peak_median is not None
            and abs(timed - peak_median) <= _PULSE_AGREE_BPM
            and (
                repeated is None
                or abs(timed - repeated) <= 20.0
            )
        ):
            rate = float(timed)
            if weak and abs(rate - float(near_bpm)) > _PULSE_NEAR_BPM:
                return None
            return rate
        return None
    if (
        repeated is None
        or peak < _PULSE_REPEAT_PEAK
        or not (_DISPLAY_BPM_MIN <= repeated <= _PULSE_BPM_MAX)
    ):
        return None
    if (
        spectral is not None
        and share >= _PULSE_SPECTRAL_SHARE
        and abs(spectral - repeated) <= _PULSE_AGREE_BPM
    ):
        # A strong repeat can stand even when the peak intervals are messy.
        # A weak repeat near 45 bpm during motion is not the wrist beat
        # when those peak intervals sit somewhere else.
        if (
            peak < 0.40
            and peak_median is not None
            and abs(peak_median - repeated) > _PULSE_AGREE_BPM
        ):
            return None
        rate = float(repeated)
        if weak and abs(rate - float(near_bpm)) > _PULSE_NEAR_BPM:
            return None
        return rate
    if (
        spectral is not None
        and share >= _PULSE_SPECTRAL_SHARE
        and abs(spectral - (2.0 * repeated)) <= _PULSE_AGREE_BPM
    ):
        rate = float(repeated)
        if weak and abs(rate - float(near_bpm)) > _PULSE_NEAR_BPM:
            return None
        return rate
    return None


def _resample_pulse(times: np.ndarray, values: np.ndarray):
    """Even 25 Hz samples. A long gap means the beat timing is not usable."""
    if len(times) < 8:
        return None, None
    gaps = np.diff(times)
    gaps = gaps[gaps > 0]
    if len(gaps) == 0:
        return None, None
    if float(np.max(gaps)) > 0.45:
        return None, None
    start = float(times[0])
    end = float(times[-1])
    grid = np.arange(start, end, 1.0 / _PULSE_FS)
    if len(grid) < int(_PULSE_FS * _PULSE_MIN_SECONDS):
        return None, None
    return grid, np.interp(grid, times, values)


def _bandpass_pulse(wave: np.ndarray, fs: float) -> Optional[np.ndarray]:
    nyquist = 0.5 * fs
    low = _PULSE_BAND_LO_HZ / nyquist
    high = min(_PULSE_BAND_HI_HZ / nyquist, 0.99)
    if low <= 0 or high <= low or len(wave) < 18:
        return None
    b, a = butter(2, [low, high], btype="band")
    try:
        return filtfilt(b, a, wave)
    except ValueError:
        return None


def _peak_median_bpm(wave: np.ndarray, fs: float) -> Optional[float]:
    """Median peak-interval rate, even when the beats are a little uneven."""
    best = None
    distance = max(1, int(round(_PULSE_REFRACTORY_SECONDS * fs)))
    for sign in (1.0, -1.0):
        signal = sign * wave
        span = float(np.percentile(signal, 90) - np.percentile(signal, 10))
        prominence = max(0.2 * span, 1e-6)
        peaks, _props = find_peaks(signal, distance=distance, prominence=prominence)
        if len(peaks) < _PULSE_MIN_INTERVALS + 1:
            continue
        intervals = np.diff(peaks) / fs
        intervals = intervals[(intervals >= 0.33) & (intervals <= 1.33)]
        if len(intervals) < _PULSE_MIN_INTERVALS:
            continue
        rate = 60.0 / float(np.median(intervals))
        score = len(intervals)
        if best is None or score > best[0]:
            best = (score, rate)
    return None if best is None else float(best[1])


def _ibi_heart_rate(wave: np.ndarray, fs: float) -> Optional[float]:
    """Median inter-beat interval, trying both infrared polarities."""
    best = None
    distance = max(1, int(round(_PULSE_REFRACTORY_SECONDS * fs)))
    for sign in (1.0, -1.0):
        signal = sign * wave
        span = float(np.percentile(signal, 90) - np.percentile(signal, 10))
        prominence = max(0.2 * span, 1e-6)
        peaks, _props = find_peaks(signal, distance=distance, prominence=prominence)
        if len(peaks) < _PULSE_MIN_INTERVALS + 1:
            continue
        intervals = np.diff(peaks) / fs
        intervals = intervals[(intervals >= 0.33) & (intervals <= 1.33)]
        if len(intervals) < _PULSE_MIN_INTERVALS:
            continue
        median = float(np.median(intervals))
        # Drop the dicrotic notch and other half-interval doubles.
        kept = intervals[(intervals >= 0.75 * median) & (intervals <= 1.25 * median)]
        if (
            len(kept) < _PULSE_MIN_INTERVALS
            or len(kept) / len(intervals) < _PULSE_MIN_KEPT_FRACTION
        ):
            continue
        centre = float(np.median(kept))
        mad = float(np.median(np.abs(kept - centre)))
        if mad > _PULSE_IBI_MAD_MAX or centre <= 0:
            continue
        rate = 60.0 / centre
        score = (len(kept), -mad)
        if best is None or score > best[0]:
            best = (score, rate)
    return None if best is None else float(best[1])


def _repeat_heart_rate(wave: np.ndarray, fs: float):
    """Heart rate from the strongest repeating period in the filtered pulse."""
    centred = wave - np.mean(wave)
    corr = correlate(centred, centred, mode="full")[len(centred) - 1 :]
    if corr[0] == 0:
        return None, 0.0
    corr = corr / corr[0]
    min_lag = max(1, int(round(fs * 60.0 / _PULSE_BPM_MAX)))
    max_lag = min(len(corr) - 1, int(round(fs * 60.0 / _DISPLAY_BPM_MIN)))
    if max_lag <= min_lag:
        return None, 0.0
    lag = min_lag + int(np.argmax(corr[min_lag : max_lag + 1]))
    if lag <= 0:
        return None, 0.0
    return 60.0 * fs / lag, float(corr[lag])


def _spectral_heart_rate(wave: np.ndarray, fs: float):
    nper = min(len(wave), int(fs * 8))
    if nper < int(fs * 4):
        return None, 0.0
    freqs, psd = welch(wave, fs=fs, nperseg=nper)
    band = (freqs >= (_DISPLAY_BPM_MIN / 60.0)) & (freqs <= (_PULSE_BPM_MAX / 60.0))
    if not np.any(band):
        return None, 0.0
    band_f = freqs[band]
    band_p = psd[band]
    index = int(np.argmax(band_p))
    total = float(np.sum(band_p)) + 1e-12
    share = float(band_p[index]) / total
    return float(band_f[index] * 60.0), share


def _finite_ir(value) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        level = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(level):
        return None
    return level


def _format_gsr(value: Optional[float]) -> str:
    if value is None:
        return "—"
    return str(int(round(value)))


def _trend_card(title, css, value, unit, detail, series, note, *, min_span: float) -> str:
    return (
        f"<section class=\"mm-card {css}\">"
        f"<header><span class=\"mm-kicker\">{title}</span>"
        "<span class=\"mm-badge\">10 s</span></header>"
        f"<div class=\"mm-value\"><span class=\"mm-num\">{value}</span>"
        f"<span class=\"mm-unit\">{unit}</span></div>"
        f"<p class=\"mm-sub\">{detail}</p>"
        f"{_bars(series, min_span=min_span)}"
        f"<p class=\"mm-note\">{note}</p>"
        "</section>"
    )


def _bars(values, *, min_span: float) -> str:
    numeric = [float(value) for value in values if value is not None]
    if not numeric:
        return "<p class=\"mm-empty\">Waiting for a 10-second window.</p>"
    lo, hi = min(numeric), max(numeric)
    if hi <= 0:
        # A run of zeros is a short baseline, not a tall band around zero.
        lo, hi = 0.0, max(min_span, 1.0)
    elif hi - lo < min_span:
        # Keep a wide scale so a few bpm, or a little ADC noise, cannot
        # stretch to the full height of the card.
        mid = (lo + hi) / 2.0
        lo = mid - min_span / 2.0
        hi = mid + min_span / 2.0
        if min(numeric) >= 0 and lo < 0:
            lo, hi = 0.0, min_span
    bars = []
    for value in values:
        if value is None:
            bars.append('<span class="mm-gap"></span>')
            continue
        height = 14 + (float(value) - lo) / (hi - lo) * 86
        bars.append(f'<span class="mm-bar" style="height:{height:.0f}%"></span>')
    return (
        '<div class="mm-spark" role="img" aria-label="10-second trend">'
        + "".join(bars)
        + "</div>"
    )


def render_dashboards(heart: HeartRateReadout, steps: StepsReadout) -> str:
    """Self-contained HTML for the two live panels. CSS is scoped to ``.mm-boards``."""
    return (
        "<div class=\"mm-boards\">"
        + _heart_card(heart)
        + _steps_card(steps)
        + _CARD_STYLE
        + _GRAPH_STYLE
        + "</div>"
    )


def format_bpm(value: Optional[float]) -> str:
    """One decimal when needed, otherwise a whole number. None is an em dash."""
    if value is None:
        return "—"
    rounded = round(float(value), 1)
    if rounded == int(rounded):
        return str(int(rounded))
    return f"{rounded:.1f}"


def accepted_bpm(
    value,
    *,
    ir=None,
    bpm_min: float = QUALITY["bpm_min"],
    bpm_max: float = QUALITY["bpm_max"],
) -> Optional[float]:
    """A beat the live screen may show.

    Infrared below the on-skin level means the optical sensor is not on
    skin, so the firmware number is ignored. A value under the display
    floor is the same no-contact noise band and is ignored as well.
    Missing infrared does not invent contact; the floor still applies.
    """
    if ir is not None and ir != "":
        try:
            level = float(ir)
        except (TypeError, ValueError):
            level = None
        if level is None or not math.isfinite(level) or level < _IR_ON_SKIN_MIN:
            return None
    floor = max(float(bpm_min), _DISPLAY_BPM_MIN)
    return _valid_bpm(value, bpm_min=floor, bpm_max=bpm_max)


def _valid_bpm(value, *, bpm_min: float, bpm_max: float) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        bpm = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(bpm) or bpm <= 0:
        return None
    if bpm < bpm_min or bpm > bpm_max:
        return None
    return bpm


def _time_ms(value, index: int) -> float:
    try:
        stamped = float(value)
    except (TypeError, ValueError):
        return float(index)
    if not math.isfinite(stamped):
        return float(index)
    return stamped


def _heart_card(heart: HeartRateReadout) -> str:
    current = format_bpm(heart.current_bpm)
    if heart.sample_count == 0:
        detail = "Waiting for heart-rate samples."
    elif heart.current_bpm is None:
        detail = "No beat in the recent window."
    else:
        detail = "Latest detected beat."
    if heart.min_bpm is None:
        span = "—"
    else:
        span = f"{format_bpm(heart.min_bpm)}–{format_bpm(heart.max_bpm)}"
    if heart.coverage is None:
        seen = "—"
    else:
        seen = f"{round(heart.coverage * 100)}%"
    return (
        "<section class=\"mm-card mm-hr\">"
        "<header><span class=\"mm-kicker\">Heart rate</span>"
        "<span class=\"mm-badge\">Estimate</span></header>"
        f"<div class=\"mm-value\"><span class=\"mm-num\">{current}</span>"
        "<span class=\"mm-unit\">bpm</span></div>"
        f"<p class=\"mm-sub\">{detail}</p>"
        f"{_sparkline(heart.series)}"
        "<footer class=\"mm-stats\">"
        f"<div><b>{span}</b><span>range</span></div>"
        f"<div><b>{seen}</b><span>samples with a beat</span></div>"
        "</footer>"
        "<p class=\"mm-note\">Unvalidated wrist estimate, not a medical heart "
        "rate. A dash means no beat was detected.</p>"
        "</section>"
    )


def _steps_card(steps: StepsReadout) -> str:
    if not steps.sensor_ok:
        bar = "<p class=\"mm-sub\">Study-session timer is paused.</p>"
    elif steps.session_seconds is None:
        bar = "<p class=\"mm-sub\">Study timer starts once movement is assessed.</p>"
    else:
        percent = round(steps.progress * 100)
        bar = (
            f"<div class=\"mm-track\" role=\"progressbar\" aria-valuenow=\"{percent}\" "
            "aria-valuemin=\"0\" aria-valuemax=\"100\">"
            f"<div class=\"mm-fill\" style=\"width:{percent}%\"></div></div>"
        )
    reminder = (
        "<p class=\"mm-reminder\">Break reminder is due.</p>" if steps.reminder else ""
    )
    sensor = "mm-live" if steps.sensor_ok else "mm-wait"
    return (
        "<section class=\"mm-card mm-steps\">"
        "<header><span class=\"mm-kicker\">Steps</span>"
        f"<span class=\"mm-badge {sensor}\">{steps.sensor_label}</span></header>"
        f"<div class=\"mm-value\"><span class=\"mm-num\">{steps.steps}</span>"
        "<span class=\"mm-unit\">total</span></div>"
        f"<p class=\"mm-pace\">{steps.steps_last_minute} in the last minute</p>"
        "<footer class=\"mm-stats\">"
        f"<div><b>{steps.movement_label}</b><span>movement</span></div>"
        f"<div><b>{steps.session_label}</b><span>study session</span></div>"
        "</footer>"
        f"{bar}{reminder}"
        "<p class=\"mm-note\">Approximate count from the wrist accelerometer, "
        "not a sport tracker. Low movement is not proof of sitting.</p>"
        "</section>"
    )


def _sparkline(series: tuple) -> str:
    """Bar trend built from plain elements.

    The dashboard HTML sanitizer drops ``<svg>``, so the trend is a row of
    spans. Heights stay in a 18–100% band so a flat trace is still visible.
    """
    if len(series) < 2:
        return "<p class=\"mm-empty\">Trend appears after two detected beats.</p>"
    values = _downsample([item[1] for item in series], 48)
    lo, hi = min(values), max(values)
    if hi - lo < 1:
        mid = (lo + hi) / 2.0
        lo, hi = mid - 1.0, mid + 1.0
    bars = []
    for value in values:
        height = 18 + (value - lo) / (hi - lo) * 82
        bars.append(f'<span class="mm-bar" style="height:{height:.0f}%"></span>')
    return (
        '<div class="mm-spark" role="img" aria-label="Recent heart-rate trend">'
        + "".join(bars)
        + "</div>"
    )


def _downsample(values: list, limit: int) -> list:
    if len(values) <= limit:
        return list(values)
    last = len(values) - 1
    indexes = {round(i * last / (limit - 1)) for i in range(limit)}
    return [values[index] for index in sorted(indexes)]


_CARD_STYLE = """
<style>
.mm-boards {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
  margin: 8px 0 18px;
  color: #1b2c29;
  font-family: "Nunito Sans", "Segoe UI", sans-serif;
}
.mm-card {
  background: #f4f7f5;
  border: 1px solid #d3dfda;
  border-radius: 20px;
  padding: 16px 18px 14px;
}
.mm-card header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.mm-kicker {
  font-size: 15px;
  font-weight: 700;
  letter-spacing: 0;
  text-transform: none;
  color: #1b2c29;
}
.mm-badge {
  font-size: 12px;
  border-radius: 999px;
  padding: 3px 8px;
  background: #dce8e3;
  color: #2c4a44;
}
.mm-live { background: #dceee6; color: #1d6b45; }
.mm-wait { background: #f3e4c8; color: #8a5a12; }
.mm-band-normal { background: #dceee6; color: #1d6b45; }
.mm-band-high { background: #f6ded4; color: #9a4a2c; }
.mm-band-low { background: #dde7f3; color: #2c5578; }
.mm-suggest {
  margin: 0 0 8px;
  padding: 8px 10px;
  border-radius: 10px;
  background: #eef4f1;
  border: 1px solid #d3dfda;
  font-size: 14px;
  line-height: 1.4;
  color: #1b2c29;
}
.mm-value {
  display: flex;
  align-items: baseline;
  gap: 8px;
  margin-top: 8px;
}
.mm-num {
  font-size: 52px;
  line-height: 0.95;
  font-weight: 700;
  letter-spacing: -0.04em;
  font-variant-numeric: tabular-nums;
}
.mm-hr .mm-num { color: #0d6e64; }
.mm-steps .mm-num { color: #8d4e38; }
.mm-unit, .mm-sub, .mm-pace, .mm-note, .mm-empty {
  color: #4d635e;
}
.mm-unit { font-size: 16px; }
.mm-sub, .mm-pace { margin: 4px 0 8px; font-size: 14px; }
.mm-stats {
  display: flex;
  gap: 18px;
  margin-top: 10px;
}
.mm-stats b { display: block; font-size: 16px; font-weight: 650; }
.mm-stats span { font-size: 12px; color: #5c6570; }
.mm-track {
  margin-top: 10px;
  height: 8px;
  border-radius: 999px;
  background: #e7dfd4;
  overflow: hidden;
}
.mm-fill { height: 100%; background: #c46a45; }
.mm-reminder { margin: 8px 0 0; color: #8a5a12; font-size: 14px; }
.mm-note { margin: 10px 0 0; font-size: 12px; line-height: 1.4; }
.mm-gsr .mm-num { color: #3a5568; }
.mm-sit { margin-top: 12px; }
.mm-sit .mm-num { font-size: 32px; color: #8d4e38; }
.mm-sit .mm-unit { font-size: 14px; }
@media (max-width: 680px) {
  .mm-boards { grid-template-columns: 1fr; }
  .mm-num { font-size: 52px; }
}
</style>
"""

_GRAPH_STYLE = """
<style>
.mm-spark {
  display: flex;
  align-items: flex-end;
  gap: 2px;
  width: 100%;
  height: 78px;
  padding: 8px;
  box-sizing: border-box;
  background: #e7eeea;
  border-radius: 12px;
}
.mm-bar {
  flex: 1 1 0;
  min-width: 2px;
  background: #0d6e64;
  border-radius: 2px 2px 0 0;
  opacity: 0.85;
}
.mm-bar:last-child { opacity: 1; }
.mm-gap {
  flex: 1 1 0;
  min-width: 2px;
  height: 8%;
  background: transparent;
}
</style>
"""

_TREND_STYLE = """
<style>
.mm-boards.mm-trends { grid-template-columns: repeat(3, minmax(0, 1fr)); }
@media (max-width: 980px) {
  .mm-boards.mm-trends { grid-template-columns: 1fr; }
}
</style>
"""
