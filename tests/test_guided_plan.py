"""Tests for guided session plans (app/activities/guide.py)."""

import sys

import pytest

from app.activities import (
    build_guided_plan,
    default_catalog,
    pattern_for,
    pattern_label,
    pattern_names,
)
from app.activities.guide import EXHALE, HOLD, INHALE, INSTRUCTION
from app.config import GUIDED


def _activity(activity_id):
    activity = default_catalog().get(activity_id)
    assert activity is not None
    return activity


def test_box_breathing_plan_alternates_phases():
    plan = build_guided_plan(_activity("box_breathing"))
    assert plan.is_breathing
    assert plan.pattern == "box"
    assert [step.kind for step in plan.steps[:4]] == [INHALE, HOLD, EXHALE, HOLD]
    assert [step.seconds for step in plan.steps[:4]] == [4, 4, 4, 4]


def test_plan_covers_requested_duration_without_undershooting():
    plan = build_guided_plan(_activity("box_breathing"), duration_seconds=180)
    cycle = sum(p["seconds"] for p in GUIDED["patterns"]["box"]["phases"])
    assert plan.total_seconds >= 180
    assert plan.total_seconds <= 180 + cycle
    assert plan.cycles >= 11
    # A duration that lands mid-cycle still ends exactly on the requested time.
    assert plan.total_seconds == pytest.approx(180.0)


def test_quick_pattern_uses_two_second_phases():
    plan = build_guided_plan(
        _activity("box_breathing"), duration_seconds=60, pattern="quick"
    )
    assert plan.pattern == "quick"
    assert [step.seconds for step in plan.steps[:2]] == [2, 2]
    assert plan.total_seconds >= 60


def test_unknown_pattern_falls_back_to_default():
    plan = build_guided_plan(_activity("slow_breathing"), pattern="does-not-exist")
    assert plan.pattern == GUIDED["default_pattern"]


def test_non_breathing_activity_uses_instruction_steps():
    activity = _activity("neck_shoulder_stretch")
    plan = build_guided_plan(activity, duration_seconds=120)
    assert not plan.is_breathing
    assert plan.steps
    assert all(step.kind == INSTRUCTION for step in plan.steps)
    assert plan.total_seconds == pytest.approx(120.0)
    assert plan.cycles == 1


def test_default_duration_comes_from_activity():
    activity = _activity("slow_breathing")
    plan = build_guided_plan(activity)
    assert plan.total_seconds >= activity.default_duration_seconds


def test_pattern_helpers():
    assert pattern_for(_activity("box_breathing")) == "box"
    assert pattern_for(_activity("slow_breathing")) == "calm"
    assert pattern_for(_activity("neck_shoulder_stretch")) is None
    assert pattern_for(_activity("cyclic_sigh")) == "sigh"
    assert "quick" in pattern_names()
    assert "2" in pattern_label("quick")


def test_plan_to_dict_round_trip_fields():
    data = build_guided_plan(_activity("box_breathing"), duration_seconds=60).to_dict()
    assert data["is_breathing"] is True
    assert data["activity_id"] == "box_breathing"
    assert isinstance(data["steps"], list)
    assert set(data["steps"][0]) == {"kind", "label", "seconds"}


def test_guide_module_is_ui_free():
    import app.activities.guide  # noqa: F401  (imports the module under test)

    assert "streamlit" not in sys.modules
