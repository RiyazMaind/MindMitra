"""Heart-rate and steps panels for the live dashboard.

Pure view models plus the HTML they render. Streamlit only mounts the
HTML; the rules live here so they can be tested without a browser.

A firmware BPM of 0 means no beat was found. It is left out of the
displayed heart rate, the same way a blank or non-finite value is.
The number on screen is an unvalidated wrist estimate, not a medical
heart rate. Step counts are approximate accelerometer edges, not a
sport-tracker total.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from typing import Optional, Sequence

from app.config import QUALITY
from app.dashboard.activity_tracker import format_duration
from app.processing.movement import DataStatus, MovementState

# The screen publishes one finished block, then holds it. Samples keep
# arriving in the background, but they stay off the page until this
# block closes. The firmware will report a beat down to 30 bpm, and a
# sensor that is not on skin often lands just above that, around 35.
# A school display treats anything under 45 as no beat. On-skin infrared
# in the bench capture sits near 90,000–130,000 counts; below 50,000 the
# optical sensor is not on skin, so that beat is left out too.
_DISPLAY_SECONDS = 10.0
_DISPLAY_BPM_MIN = 45.0
_IR_ON_SKIN_MIN = 50_000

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


def render_trend_graphs(trends: TenSecondTrends) -> str:
    """Three graphs: 10-second heart rate, GSR, and steps. No data table."""
    return (
        "<div class=\"mm-boards mm-trends\">"
        + _trend_card(
            "Heart rate",
            "mm-hr",
            format_bpm(trends.bpm),
            "bpm",
            "10-second average",
            [point.bpm for point in trends.points],
            "Unvalidated wrist estimate, not a medical heart rate. "
            "The number is the average of the last finished 10 seconds "
            "and stays still while the next 10 seconds are collected. "
            "A sensor that is not on skin shows no beat.",
            min_span=40.0,
        )
        + _trend_card(
            "GSR",
            "mm-gsr",
            _format_gsr(trends.gsr),
            "ADC",
            "10-second average",
            [point.gsr for point in trends.points],
            "The number is the average sensor count of the last finished "
            "10 seconds. The scale stays wide so contact noise stays small.",
            min_span=400.0,
        )
        + _trend_card(
            "Steps",
            "mm-steps",
            "—" if trends.steps is None else str(int(trends.steps)),
            "in 10 s",
            "10-second count",
            [None if point.steps is None else float(point.steps) for point in trends.points],
            "Steps counted in each finished 10-second block. Approximate, not a sport tracker.",
            min_span=10.0,
        )
        + _STYLE
        + _TREND_STYLE
        + "</div>"
    )


def _sample_time(row: dict) -> float:
    try:
        stamped = float(row.get("t"))
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(stamped):
        return 0.0
    return stamped


def _valid_gsr(value) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        gsr = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(gsr):
        return None
    return gsr


def _bucket(chunk: Sequence[dict], *, bpm_min: float, bpm_max: float) -> TrendPoint:
    if not chunk:
        return TrendPoint(None, None, None)
    beats = []
    conductances = []
    steps = 0
    for row in chunk:
        bpm = accepted_bpm(
            row.get("bpm"),
            ir=row.get("ir"),
            bpm_min=bpm_min,
            bpm_max=bpm_max,
        )
        if bpm is not None:
            beats.append(bpm)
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
        None if not beats else float(statistics.mean(beats)),
        None if not conductances else float(statistics.mean(conductances)),
        steps,
    )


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
        f"<p class=\"mm-note\">{note} Each bar is one finished 10 seconds, oldest to newest.</p>"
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
        + _STYLE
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


_STYLE = """
<style>
.mm-boards {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
  margin: 4px 0 12px;
  color: #1c2430;
  font-family: "Segoe UI", sans-serif;
}
.mm-card {
  background: #f6f3ee;
  border: 1px solid #e3dbd0;
  border-radius: 18px;
  padding: 16px 18px 12px;
}
.mm-card header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.mm-kicker {
  font-size: 13px;
  font-weight: 650;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: #5c6570;
}
.mm-badge {
  font-size: 12px;
  border-radius: 999px;
  padding: 3px 8px;
  background: #efe6da;
  color: #6a5644;
}
.mm-live { background: #dceee6; color: #1d6b45; }
.mm-wait { background: #f3e4c8; color: #8a5a12; }
.mm-value {
  display: flex;
  align-items: baseline;
  gap: 8px;
  margin-top: 8px;
}
.mm-num {
  font-size: 64px;
  line-height: 0.95;
  font-weight: 650;
  letter-spacing: -0.04em;
}
.mm-hr .mm-num { color: #0f6e6b; }
.mm-steps .mm-num { color: #9a4d2f; }
.mm-unit, .mm-sub, .mm-pace, .mm-note, .mm-empty {
  color: #5c6570;
}
.mm-unit { font-size: 16px; }
.mm-sub, .mm-pace { margin: 4px 0 8px; font-size: 14px; }
.mm-spark {
  display: flex;
  align-items: flex-end;
  gap: 2px;
  width: 100%;
  height: 78px;
  padding: 8px;
  box-sizing: border-box;
  background: #fffdf9;
  border-radius: 12px;
}
.mm-bar {
  flex: 1 1 0;
  min-width: 2px;
  background: #0f6e6b;
  border-radius: 2px 2px 0 0;
  opacity: 0.85;
}
.mm-bar:last-child { opacity: 1; }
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
.mm-gsr .mm-num { color: #315f8a; }
.mm-gap {
  flex: 1 1 0;
  min-width: 2px;
  height: 8%;
  background: transparent;
}
@media (max-width: 680px) {
  .mm-boards { grid-template-columns: 1fr; }
  .mm-num { font-size: 52px; }
}
</style>
"""

_TREND_STYLE = """
<style>
.mm-boards.mm-trends { grid-template-columns: repeat(3, minmax(0, 1fr)); }
.mm-trends .mm-spark { height: 120px; }
.mm-gsr .mm-bar { background: #315f8a; }
.mm-steps .mm-bar { background: #9a4d2f; }
@media (max-width: 980px) {
  .mm-boards.mm-trends { grid-template-columns: 1fr; }
}
</style>
"""
