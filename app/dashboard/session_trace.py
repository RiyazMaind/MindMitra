"""Readings collected during a guided activity.

The live reader keeps only a short recent buffer, so the activity copies
each new sample as it arrives. After the session, those samples become a
graph of heart rate and skin response over time. Missing beats and
disconnected pads stay blank. The graph describes the sensor; it does
not decide whether the activity helped.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional, Sequence

from app.config import QUALITY
from app.dashboard.readouts import _bucket, format_bpm

_WINDOW_SECONDS = 10.0
_HEART_WINDOW_SECONDS = 20.0
_HEART_MIN_SPAN = 20.0
_GSR_MIN_SPAN = 80.0


@dataclass(frozen=True)
class SessionPoint:
    """One window of the activity. None means that window had no usable reading."""

    elapsed: float
    heart: Optional[float]
    gsr: Optional[float]


def collect_activity_samples(
    existing: Sequence[dict],
    trace: Sequence[dict],
    *,
    started_at: float,
    ended_at: Optional[float] = None,
) -> list:
    """Keep readings from the activity start through the end.

    Samples from before the activity are left out. A sample already kept
    is not added again. Missing values stay as they arrived.
    """
    kept = [dict(row) for row in (existing or ())]
    last_t = None
    if kept:
        last_t = max(_sample_time(row) for row in kept)
    start = float(started_at)
    end = None if ended_at is None else float(ended_at)
    for row in trace or ():
        stamp = _sample_time(row)
        if stamp < start:
            continue
        if end is not None and stamp > end:
            continue
        if last_t is not None and stamp <= last_t:
            continue
        kept.append(dict(row))
        last_t = stamp
    return kept


def session_trace_points(
    samples: Sequence[dict],
    *,
    started_at: float,
    ended_at: float,
    window: float = _WINDOW_SECONDS,
    bpm_min: float = QUALITY["bpm_min"],
    bpm_max: float = QUALITY["bpm_max"],
) -> tuple:
    """Heart rate and skin response for each window of the activity.

    Skin response uses that window. Heart rate uses the same window,
    and if that slice has no usable beat it looks back up to 20 seconds
    so a live wrist pulse can still be graphed.
    """
    start = float(started_at)
    end = float(ended_at)
    span = float(window) if float(window) > 0 else _WINDOW_SECONDS
    duration = end - start
    if duration <= 0:
        return ()
    count = max(1, int(math.ceil(duration / span)))
    ordered = sorted(samples or (), key=_sample_time)
    points = []
    for index in range(count):
        window_start = start + index * span
        window_end = start + (index + 1) * span
        last = index == count - 1
        chunk = [
            row
            for row in ordered
            if window_start <= _sample_time(row) < window_end
            or (last and window_start <= _sample_time(row) <= end)
        ]
        previous = points[-1].heart if points else None
        bucket = _bucket(chunk, bpm_min=bpm_min, bpm_max=bpm_max, near_bpm=previous)
        heart = bucket.bpm
        if heart is None:
            lookback_end = end if last else window_end
            lookback_start = max(start, lookback_end - _HEART_WINDOW_SECONDS)
            lookback = [
                row
                for row in ordered
                if lookback_start <= _sample_time(row) < lookback_end
                or (last and lookback_start <= _sample_time(row) <= end)
            ]
            heart = _bucket(
                lookback, bpm_min=bpm_min, bpm_max=bpm_max, near_bpm=previous
            ).bpm
        points.append(
            SessionPoint(
                elapsed=float(index) * span,
                heart=heart,
                gsr=bucket.gsr,
            )
        )
    return tuple(points)


def render_session_graph(points: Sequence[SessionPoint], *, duration_seconds: float) -> str:
    """Bar graph of heart rate and skin response across the session."""
    rows = tuple(points or ())
    usable = any(point.heart is not None or point.gsr is not None for point in rows)
    if not rows or not usable:
        return (
            '<section class="mm-session-graph">'
            "<p>No readings were collected during this activity.</p>"
            "</section>"
        )
    duration = max(0.0, float(duration_seconds))
    heart_values = [point.heart for point in rows]
    gsr_values = [point.gsr for point in rows]
    return (
        '<section class="mm-session-graph">'
        "<style>"
        ".mm-session-graph{background:#f4f7f5;border:1px solid #d3dfda;"
        "border-radius:20px;padding:16px 18px 14px;margin:8px 0 18px;"
        'color:#1b2c29;font-family:"Nunito Sans","Segoe UI",sans-serif;}'
        ".mm-session-graph h4{margin:0 0 10px;font-size:1.05rem;}"
        ".mm-session-graph .mm-series{margin:12px 0 4px;font-weight:700;}"
        ".mm-session-graph .mm-spark{display:flex;align-items:flex-end;gap:2px;"
        "width:100%;height:92px;padding:8px;box-sizing:border-box;"
        "background:#e7eeea;border-radius:12px;}"
        ".mm-session-graph .mm-bar{flex:1 1 0;min-width:2px;border-radius:2px 2px 0 0;}"
        ".mm-session-graph .mm-hr-bar{background:#0d6e64;}"
        ".mm-session-graph .mm-gsr-bar{background:#3a5568;}"
        ".mm-session-graph .mm-gap{flex:1 1 0;min-width:2px;height:8%;background:transparent;}"
        ".mm-session-graph .mm-ends,.mm-session-graph .mm-axis{"
        "display:flex;justify-content:space-between;color:#4d635e;font-size:13px;margin-top:6px;}"
        ".mm-session-graph .mm-note{margin:12px 0 0;font-size:12px;line-height:1.4;color:#4d635e;}"
        "</style>"
        "<h4>Readings during this activity</h4>"
        + _series("Heart rate", heart_values, "bpm", "mm-hr-bar", _HEART_MIN_SPAN, _heart_label)
        + _series("Skin response", gsr_values, "", "mm-gsr-bar", _GSR_MIN_SPAN, _gsr_label)
        + '<div class="mm-axis"><span>0:00</span><span>'
        + _clock(duration)
        + "</span></div>"
        + '<p class="mm-note">These readings describe the sensor during the activity. '
        "They do not decide how you feel.</p>"
        "</section>"
    )


def _series(title, values, unit, bar_class, min_span, label) -> str:
    start = next((value for value in values if value is not None), None)
    end = next((value for value in reversed(values) if value is not None), None)
    unit_text = f" {unit}" if unit else ""
    return (
        f'<p class="mm-series">{title}</p>'
        + _bars(values, bar_class=bar_class, min_span=min_span, label=title)
        + '<div class="mm-ends"><span>'
        + ("" if start is None else f"{label(start)}{unit_text} at the start")
        + "</span><span>"
        + ("" if end is None else f"{label(end)}{unit_text} at the end")
        + "</span></div>"
    )


def _bars(values, *, bar_class: str, min_span: float, label: str) -> str:
    numeric = [float(value) for value in values if value is not None]
    if not numeric:
        return f'<p class="mm-note">{label} could not be graphed.</p>'
    lo, hi = min(numeric), max(numeric)
    if hi - lo < min_span:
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
        bars.append(
            f'<span class="mm-bar {bar_class}" style="height:{height:.0f}%"></span>'
        )
    return (
        f'<div class="mm-spark" role="img" aria-label="{label} during the activity">'
        + "".join(bars)
        + "</div>"
    )


def _heart_label(value: float) -> str:
    return format_bpm(value)


def _gsr_label(value: float) -> str:
    rounded = round(float(value), 1)
    if rounded == int(rounded):
        return str(int(rounded))
    return f"{rounded:.1f}"


def _clock(seconds: float) -> str:
    total = max(0, int(round(float(seconds))))
    minutes, rest = divmod(total, 60)
    return f"{minutes}:{rest:02d}"


def _sample_time(row: dict) -> float:
    try:
        stamped = float(row.get("t"))
    except (TypeError, ValueError, AttributeError):
        return 0.0
    if not math.isfinite(stamped):
        return 0.0
    return stamped
