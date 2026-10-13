"""MindMitra - Activities module.

The configurable activity catalogue: what wellbeing activities exist, the
student needs they suit, and their duration ranges.  The catalogue is the
single source of truth for activities and is consumed by the
recommendation and personalization modules.

    from app.activities import default_catalog

    catalog = default_catalog()
    catalog.for_need("relaxation", available_time_seconds=180)
"""

from app.activities.catalog import Activity, ActivityCatalog, default_catalog
from app.activities.guide import (
    GuideStep,
    GuidedPlan,
    build_guided_plan,
    pattern_for,
    pattern_label,
    pattern_names,
)

__all__ = [
    "Activity",
    "ActivityCatalog",
    "default_catalog",
    "GuideStep",
    "GuidedPlan",
    "build_guided_plan",
    "pattern_for",
    "pattern_label",
    "pattern_names",
]
