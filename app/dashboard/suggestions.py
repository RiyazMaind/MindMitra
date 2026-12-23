"""Choosing an activity to suggest for a finished reading.

A band (high or low) maps to a student need, and the suggestion names the
least-used activity that suits that need. Rotating by usage keeps the
cards from always naming the same breathing activity and walks a new
student through the catalogue one activity at a time.

Counts are plain ``{activity_id: starts}`` dictionaries, so the rules can
be tested without a database or a browser.
"""

from __future__ import annotations

from typing import Mapping, Optional, Tuple

from app.config import ACTIVITIES

# Which student need a reading's band points at. Only bands that need a
# suggestion appear here, so a normal reading, or one the cards did not
# show, suggests nothing. The needs are ones the session picker offers,
# which is what lets the dashboard's button land on the suggested
# activity (see guided_ui.jump_to_activity).
_BAND_NEED = {
    ("heart", "high"): "relaxation",
    ("heart", "low"): "tiredness",
    ("gsr", "high"): "relaxation",
}

_CATALOGUE_IDS = tuple(item["id"] for item in ACTIVITIES)


def band_need(kind: str, band: Optional[str]) -> Optional[str]:
    """Student need a reading's band points at, else None.

    ``kind`` is ``"heart"`` or ``"gsr"`` and ``band`` is the label the
    card already shows. A band with no entry suggests nothing.
    """
    if band is None:
        return None
    return _BAND_NEED.get((kind, band))


def need_activities(need: str) -> list:
    """Catalogue ids that suit ``need``, in catalogue order."""
    return [item["id"] for item in ACTIVITIES if need in item["needs"]]


def suggest_activity(
    need: str, counts: Optional[Mapping[str, int]] = None
) -> Optional[str]:
    """Least-used activity for ``need``; ties keep catalogue order.

    An activity nobody has started yet wins over one already started, so
    a new student is offered fresh activities rather than the first
    breathing exercise in the list every time.
    """
    candidates = need_activities(need)
    if not candidates:
        return None
    usage = counts or {}
    best = candidates[0]
    best_count = _count(usage, best)
    for activity_id in candidates[1:]:
        count = _count(usage, activity_id)
        if count < best_count:
            best, best_count = activity_id, count
    return best


def merge_counts(*counts: Optional[Mapping[str, int]]) -> dict:
    """Add usage counts together. Blank or unusable entries are skipped."""
    merged: dict = {}
    for mapping in counts:
        if not mapping:
            continue
        for activity_id, value in mapping.items():
            number = _as_count(value)
            if number:
                key = str(activity_id)
                merged[key] = merged.get(key, 0) + number
    return merged


def coverage(counts: Optional[Mapping[str, int]]) -> Tuple[int, int]:
    """``(tried, total)`` catalogue activities started at least once."""
    usage = counts or {}
    tried = sum(1 for activity_id in _CATALOGUE_IDS if _count(usage, activity_id))
    return tried, len(_CATALOGUE_IDS)


def untried_exclusions(
    activity_ids, counts: Optional[Mapping[str, int]] = None
) -> Tuple[str, ...]:
    """Activities to leave out so an automatic pick offers an untried one.

    Returns the ids that have already been started, which is what stops
    "Let MindMitra choose for me" from naming the same first activity
    every time and leaving the coverage count stuck. Empty when every
    candidate has been tried (there is nothing left to rotate to) or
    when none has (nothing to leave out) - either way the caller must
    pass no exclusions, because emptying the engine's pool makes it fall
    back to a neutral break.
    """
    ids = [str(activity_id) for activity_id in activity_ids]
    if not ids:
        return ()
    tried = [activity_id for activity_id in ids if _count(counts or {}, activity_id)]
    if not tried or len(tried) == len(ids):
        return ()
    return tuple(tried)


def activity_option_label(
    name: str, counts: Optional[Mapping[str, int]], activity_id: str
) -> str:
    """Picker label for one activity, marked when it is still untried.

    The mark is what turns the coverage caption into a nudge the student
    can act on: they can see which activities are left to try.
    """
    if _count(counts or {}, activity_id):
        return name
    return f"{name} — not tried yet"


def _count(usage: Mapping[str, int], activity_id: str) -> int:
    return _as_count(usage.get(activity_id, 0))


def _as_count(value) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return 0
    return number if number > 0 else 0
