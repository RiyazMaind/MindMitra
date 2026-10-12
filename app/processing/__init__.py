"""MindMitra - Processing module.

Signal-processing layer (docs/ARCHITECTURE.md).  Phase 2 implements the
sensor data quality and validation checks in ``app.processing.quality``.

    - Per-reading checks: non-finite, missing, beat validity, ranges,
      GSR rails, accel-magnitude consistency, staleness.
    - Window-level motion checks: stationary gravity sanity, movement,
      gyro bias.

Checks annotate readings; they never mutate or drop raw data.
"""

from app.processing.quality import (
    CheckOutcome,
    MotionQuality,
    ReadingQuality,
    StreamQuality,
    assess_motion_window,
    assess_readings,
    assess_reading,
    check_accel_magnitude_consistency,
    check_beat_validity,
    check_gsr_rails,
    check_missing,
    check_motion_window,
    check_non_finite,
    check_ranges,
    check_staleness,
    default_limits,
    load_raw_readings,
    run_quality_on_csv,
    write_quality_csv,
)

__all__ = [
    "CheckOutcome",
    "MotionQuality",
    "ReadingQuality",
    "StreamQuality",
    "assess_motion_window",
    "assess_readings",
    "assess_reading",
    "check_accel_magnitude_consistency",
    "check_beat_validity",
    "check_gsr_rails",
    "check_missing",
    "check_motion_window",
    "check_non_finite",
    "check_ranges",
    "check_staleness",
    "default_limits",
    "load_raw_readings",
    "run_quality_on_csv",
    "write_quality_csv",
]
