"""MindMitra - Baseline module (planned).

Holds per-student feature baselines used only to make pre-activity and
post-activity windows **comparable**, never to classify a student.  A
baseline is a robust summary (e.g. median and spread) of a quiet,
good-quality window; it is versioned and refreshed cautiously so a short
artifact cannot redefine it.

Not implemented yet: within-session baselines are supported by
``app.processing.features`` (``baseline_readings`` / ``baseline_adc``).
Per-student collection, storage, and versioning remain planned.
See docs/SENSOR_PROCESSING.md and docs/DATA_MODEL.md.
"""

__all__ = []
