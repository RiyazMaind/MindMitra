"""Tests for the configurable activity catalogue."""

import pytest

from app.activities import ActivityCatalog, default_catalog
from app.config import ACTIVITY_CATEGORIES, NEEDS


def test_default_catalog_loads_configured_activities():
    catalog = default_catalog()
    assert len(catalog.list()) > 0
    for activity in catalog.list():
        assert activity.category in ACTIVITY_CATEGORIES
        assert activity.min_duration_seconds <= activity.default_duration_seconds
        assert activity.default_duration_seconds <= activity.max_duration_seconds


def test_get_returns_activity_or_none():
    catalog = default_catalog()
    activity = catalog.get("box_breathing")
    assert activity is not None
    assert activity.name
    assert catalog.get("does-not-exist") is None


def test_for_need_filters_by_need_and_time():
    catalog = default_catalog()
    relaxed = catalog.for_need("relaxation")
    assert relaxed and all(a.suits_need("relaxation") for a in relaxed)

    # Nothing can fit in 5 seconds if every relaxation activity needs 60s+.
    assert catalog.for_need("relaxation", available_time_seconds=5) == ()


def test_for_need_respects_exclusions_and_category():
    catalog = default_catalog()
    all_breaks = catalog.for_need("break")
    first = all_breaks[0]
    remaining = catalog.for_need("break", exclude=[first.activity_id])
    assert first.activity_id not in {a.activity_id for a in remaining}

    breathing = catalog.for_need("break", category="breathing")
    assert all(a.category == "breathing" for a in breathing)


def test_suggested_duration_respects_available_time():
    catalog = default_catalog()
    activity = catalog.get("box_breathing")
    assert activity.suggested_duration(None) == activity.default_duration_seconds
    assert activity.suggested_duration(120) == 120
    assert activity.suggested_duration(9999) == activity.default_duration_seconds


def test_catalog_from_custom_dicts():
    catalog = ActivityCatalog.from_dicts(
        [
            {
                "id": "custom",
                "name": "Custom",
                "category": "breathing",
                "needs": ["relaxation"],
                "default_duration_seconds": 60,
                "min_duration_seconds": 30,
                "max_duration_seconds": 120,
            }
        ]
    )
    assert catalog.get("custom").category == "breathing"


def test_catalog_rejects_duplicate_ids():
    with pytest.raises(ValueError, match="Duplicate"):
        ActivityCatalog.from_dicts(
            [
                {"id": "dup", "category": "break", "default_duration_seconds": 60},
                {"id": "dup", "category": "break", "default_duration_seconds": 60},
            ]
        )


def test_catalog_rejects_unknown_category():
    with pytest.raises(ValueError, match="category"):
        ActivityCatalog.from_dicts(
            [{"id": "x", "category": "not-a-category", "default_duration_seconds": 60}]
        )


def test_needs_config_exposes_core_options():
    for need in ("relaxation", "focus", "restless", "tiredness", "break"):
        assert need in NEEDS
