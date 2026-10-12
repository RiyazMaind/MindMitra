"""MindMitra - Processing module.

Signal-processing layer (docs/ARCHITECTURE.md).  Phase 2 implements the
sensor data quality and validation checks in ``app.processing.quality``.
Phase 3 implements windowed feature extraction in
``app.processing.features``.

    - Per-reading checks: non-finite, missing, beat validity, ranges,
      GSR rails, accel-magnitude consistency, staleness.
    - Window-level motion checks: stationary gravity sanity, movement,
      gyro bias.
    - Window features: heart-rate summaries, GSR baseline/relative
      change, accelerometer magnitude/variability, gyro activity, and a
      signal-quality summary.

Checks annotate readings and features read (never mutate) raw data.
"""

from app.processing.features import (
    FEATURE_VERSION,
    WINDOW_FEATURE_COLUMNS,
    AccelFeatures,
    FeatureValue,
    GsrFeatures,
    GyroFeatures,
    HeartRateFeatures,
    WindowFeatures,
    WindowMeta,
    WindowQualitySummary,
    compute_accel_features,
    compute_gsr_baseline,
    compute_gsr_features,
    compute_gyro_features,
    compute_heart_rate_features,
    compute_window_features,
    compute_windows,
    default_feature_config,
    run_features_on_csv,
    summarize_window_quality,
    write_features_csv,
)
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
    # Phase 2 - quality & validation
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
    # Phase 3 - windowed feature extraction
    "FEATURE_VERSION",
    "WINDOW_FEATURE_COLUMNS",
    "AccelFeatures",
    "FeatureValue",
    "GsrFeatures",
    "GyroFeatures",
    "HeartRateFeatures",
    "WindowFeatures",
    "WindowMeta",
    "WindowQualitySummary",
    "compute_accel_features",
    "compute_gsr_baseline",
    "compute_gsr_features",
    "compute_gyro_features",
    "compute_heart_rate_features",
    "compute_window_features",
    "compute_windows",
    "default_feature_config",
    "run_features_on_csv",
    "summarize_window_quality",
    "write_features_csv",
]
