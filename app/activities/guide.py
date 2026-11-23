"""Guided session plans built from the activity catalogue.

A *guided plan* turns an :class:`~app.activities.catalog.Activity` into an
ordered list of timed :class:`GuideStep` objects that a UI can play back:

    - **Breathing** activities expand a configurable in/hold/out/hold
      pattern (``app.config.GUIDED``) into repeated cycles until the
      requested duration is reached.
    - **Other** activities split their instruction text into timed steps so
      the student is walked through the activity one instruction at a time.

This module carries only timing and labels; it contains no physiology and
imports no UI toolkit, so it can be unit-tested and reused (e.g. from a CLI
or a voice guide).  See docs/RECOMMENDATION_ENGINE.md and docs/ROADMAP.md
(Phase 4).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional, Tuple

from app.activities.catalog import Activity
from app.config import GUIDED

BREATHING_CATEGORY = "breathing"

INHALE = "inhale"
EXHALE = "exhale"
HOLD = "hold"
INSTRUCTION = "instruction"

_BREATHING_KINDS = frozenset({INHALE, EXHALE, HOLD})
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")

__all__ = [
    "BREATHING_CATEGORY",
    "EXHALE",
    "GuideStep",
    "GuidedPlan",
    "HOLD",
    "INHALE",
    "INSTRUCTION",
    "build_guided_plan",
    "pattern_label",
    "pattern_names",
    "pattern_for",
]


@dataclass(frozen=True)
class GuideStep:
    """One timed step of a guided activity."""

    kind: str
    label: str
    seconds: float
    figure: str = ""

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "label": self.label,
            "seconds": self.seconds,
            "figure": self.figure,
        }


@dataclass(frozen=True)
class GuidedPlan:
    """An ordered, timed plan derived from an activity."""

    activity_id: str
    name: str
    category: str
    steps: Tuple[GuideStep, ...] = field(default_factory=tuple)
    instructions: str = ""
    safety_notes: str = ""
    accessibility: str = ""
    pattern: Optional[str] = None

    @property
    def is_breathing(self) -> bool:
        return any(step.kind in _BREATHING_KINDS for step in self.steps)

    @property
    def total_seconds(self) -> float:
        return float(sum(step.seconds for step in self.steps))

    @property
    def cycles(self) -> int:
        """Number of full breathing cycles (1 for non-breathing plans)."""
        inhales = sum(1 for step in self.steps if step.kind == INHALE)
        return inhales or 1

    def to_dict(self) -> dict:
        return {
            "activity_id": self.activity_id,
            "name": self.name,
            "category": self.category,
            "steps": [step.to_dict() for step in self.steps],
            "instructions": self.instructions,
            "safety_notes": self.safety_notes,
            "accessibility": self.accessibility,
            "pattern": self.pattern,
            "is_breathing": self.is_breathing,
            "total_seconds": self.total_seconds,
            "cycles": self.cycles,
        }


def pattern_names() -> Tuple[str, ...]:
    """Return the configured breathing pattern names, in config order."""
    return tuple(GUIDED["patterns"].keys())


def pattern_label(name: str) -> str:
    """Human-readable label for a breathing pattern name."""
    pattern = GUIDED["patterns"].get(name)
    return pattern["label"] if pattern else name


def pattern_for(activity: Activity) -> Optional[str]:
    """Return the default breathing pattern name for an activity, if any."""
    if activity.category != BREATHING_CATEGORY:
        return None
    name = GUIDED["activity_patterns"].get(activity.activity_id)
    if name in GUIDED["patterns"]:
        return name
    return GUIDED["default_pattern"]


def _breathing_figure(kind: str, label: str) -> str:
    if kind == INHALE and "sip" in label.lower():
        return "sip"
    if kind in (INHALE, EXHALE, HOLD):
        return kind
    return "ready"


def _breathing_steps(pattern: str, duration_seconds: float) -> Tuple[GuideStep, ...]:
    phases = GUIDED["patterns"][pattern]["phases"]
    cycle_seconds = sum(float(p["seconds"]) for p in phases)
    if cycle_seconds <= 0:
        raise ValueError(f"Breathing pattern {pattern!r} has no duration")

    steps = []
    elapsed = 0.0
    while elapsed < duration_seconds:
        for phase in phases:
            label = str(phase["label"])
            kind = str(phase["kind"])
            steps.append(
                GuideStep(
                    kind=kind,
                    label=label,
                    seconds=float(phase["seconds"]),
                    figure=_breathing_figure(kind, label),
                )
            )
            elapsed += float(phase["seconds"])
            if elapsed >= duration_seconds:
                break
    return tuple(steps)


def _instruction_steps(
    activity: Activity, duration_seconds: float
) -> Tuple[GuideStep, ...]:
    text = activity.instructions.strip() or activity.name
    sentences = [part.strip() for part in _SENTENCE_SPLIT.split(text) if part.strip()]
    if not sentences:
        sentences = [activity.name]
    share = duration_seconds / len(sentences)
    return tuple(
        GuideStep(
            kind=INSTRUCTION,
            label=sentence,
            seconds=share,
            figure=f"{activity.activity_id}:{index}",
        )
        for index, sentence in enumerate(sentences)
    )


def build_guided_plan(
    activity: Activity,
    *,
    duration_seconds: Optional[int] = None,
    pattern: Optional[str] = None,
) -> GuidedPlan:
    """Build a timed :class:`GuidedPlan` for ``activity``.

    ``duration_seconds`` defaults to the activity's default duration.
    ``pattern`` overrides which breathing pace to use for breathing
    activities; unknown names fall back to the configured default.
    """
    duration = max(1.0, float(duration_seconds or activity.default_duration_seconds))

    used_pattern: Optional[str] = None
    if activity.category == BREATHING_CATEGORY:
        used_pattern = pattern or pattern_for(activity) or GUIDED["default_pattern"]
        if used_pattern not in GUIDED["patterns"]:
            used_pattern = GUIDED["default_pattern"]
        steps = _breathing_steps(used_pattern, duration)
    else:
        steps = _instruction_steps(activity, duration)

    return GuidedPlan(
        activity_id=activity.activity_id,
        name=activity.name,
        category=activity.category,
        steps=steps,
        instructions=activity.instructions,
        safety_notes=activity.safety_notes,
        accessibility=activity.accessibility,
        pattern=used_pattern,
    )
