"""Choosing which activity a reading suggests.

The dashboard must not always name the same breathing activity, so a
band maps to a need and the least-used activity for that need is the
suggestion. The counts are plain dictionaries, which is what lets the
same rules drive a saved pilot session and a demo run.
"""

from app.config import ACTIVITIES
from app.dashboard.suggestions import (
    activity_option_label,
    band_need,
    coverage,
    merge_counts,
    need_activities,
    suggest_activity,
    untried_exclusions,
)


def test_band_need_maps_only_the_bands_that_need_a_suggestion():
    assert band_need("heart", "high") == "relaxation"
    assert band_need("heart", "low") == "tiredness"
    assert band_need("gsr", "high") == "relaxation"
    assert band_need("heart", "normal") is None
    assert band_need("gsr", "normal") is None
    assert band_need("heart", None) is None
    assert band_need("gsr", None) is None
    assert band_need("pulse", "high") is None


def test_need_activities_lists_the_catalogue_that_suits_the_need():
    relaxation = need_activities("relaxation")
    assert relaxation == [item["id"] for item in ACTIVITIES if "relaxation" in item["needs"]]
    assert "box_breathing" in relaxation
    assert "box_breathing" not in need_activities("tiredness")


def test_suggest_activity_defaults_to_the_first_catalogue_match():
    assert suggest_activity("relaxation") == "box_breathing"
    assert suggest_activity("tiredness") == "neck_shoulder_stretch"


def test_suggest_activity_rotates_to_the_least_used_candidate():
    counts = {"box_breathing": 2, "slow_breathing": 1}
    assert suggest_activity("relaxation", counts) == "cyclic_sigh"
    counts["cyclic_sigh"] = 5
    assert suggest_activity("relaxation", counts) == "five_finger_breathing"


def test_suggest_activity_keeps_catalogue_order_on_a_tie():
    counts = {activity_id: 2 for activity_id in need_activities("relaxation")}
    assert suggest_activity("relaxation", counts) == "box_breathing"


def test_suggest_activity_is_none_when_no_activity_suits_the_need():
    assert suggest_activity("not-a-need") is None


def test_suggest_activity_tolerates_junk_counts():
    counts = {"box_breathing": "two", "slow_breathing": None, "cyclic_sigh": -4}
    assert suggest_activity("relaxation", counts) == "box_breathing"


def test_merge_counts_adds_saved_and_session_totals():
    merged = merge_counts({"box_breathing": 2}, {"box_breathing": 1, "eye_rest": 3})
    assert merged == {"box_breathing": 3, "eye_rest": 3}


def test_merge_counts_skips_blank_and_unusable_entries():
    assert merge_counts(None, {}, {"box_breathing": 0, "eye_rest": -2}) == {}
    assert merge_counts({"box_breathing": "3", "eye_rest": None}) == {"box_breathing": 3}


def test_coverage_counts_catalogue_activities_started_at_least_once():
    assert coverage(None) == (0, len(ACTIVITIES))
    assert coverage({"box_breathing": 4, "not_in_catalogue": 9}) == (1, len(ACTIVITIES))
    tried, total = coverage({"box_breathing": 1, "eye_rest": 2})
    assert tried == 2
    assert total == len(ACTIVITIES)


def test_activity_option_label_marks_an_activity_the_student_has_not_tried():
    assert activity_option_label("Eye rest", None, "eye_rest") == "Eye rest — not tried yet"
    assert activity_option_label("Eye rest", {"eye_rest": 1}, "eye_rest") == "Eye rest"
    assert (
        activity_option_label("Eye rest", {"box_breathing": 3}, "eye_rest")
        == "Eye rest — not tried yet"
    )


def test_untried_exclusions_leaves_out_only_what_has_been_tried():
    candidates = ["box_breathing", "slow_breathing", "cyclic_sigh", "eye_rest"]
    counts = {"box_breathing": 2, "eye_rest": 1}
    assert untried_exclusions(candidates, counts) == ("box_breathing", "eye_rest")


def test_untried_exclusions_is_empty_when_nobody_has_tried_anything():
    candidates = ["box_breathing", "slow_breathing"]
    assert untried_exclusions(candidates, {}) == ()
    assert untried_exclusions(candidates, None) == ()


def test_untried_exclusions_is_empty_when_everything_has_been_tried():
    # Emptying the engine's pool would make it fall back to a neutral
    # break instead of offering a repeat, so a full set is left alone.
    candidates = ["box_breathing", "slow_breathing"]
    counts = {"box_breathing": 1, "slow_breathing": 4}
    assert untried_exclusions(candidates, counts) == ()


def test_untried_exclusions_is_empty_for_no_candidates():
    assert untried_exclusions([], {"box_breathing": 1}) == ()
