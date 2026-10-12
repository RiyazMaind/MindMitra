# Windowed Feature Extraction

This document describes the implemented Phase 3 feature layer:
`app/processing/features.py` (exported from `app.processing`).

## Purpose and scope

Feature extraction turns windows of validated raw readings into compact,
comparable numbers for later phases. It is deliberately **descriptive**, not
diagnostic.

Implemented:

- windowed heart-rate summaries (from the firmware BPM estimate);
- GSR baseline and baseline-relative change (raw ADC counts);
- accelerometer magnitude and variability;
- gyroscope activity (magnitude);
- a per-window signal-quality summary built from Phase 2 flags.

Deliberately **out of scope**:
- stress/arousal classification (`LOW`/`NORMAL`/`ELEVATED`) and ML;
- recommendations, interventions, or activity selection;
- per-person baseline storage and versioning (a later phase);
- unit calibration — motion scales remain provisional.

## Principles

1. Raw readings are immutable; feature functions only read them.
2. **Sensor availability is separate from signal quality.** Usable samples are
   selected, flagged samples are excluded — never corrected.
3. **A truncated value and a genuine zero are different.** `FeatureValue.value`
   is `None` iff `available is False`. A computed `0.0` with `available True`
   is a real measured zero (e.g. constant heart rate → `std_bpm == 0.0`).
4. Reliability is reported separately from availability: a feature can be
   available but `reliable=False` (e.g. low beat coverage, movement, GSR rails).
5. **Motion values are provisional** (`motion_sensor_scale_unverified`) until the
   chip identity and scale factors are confirmed (`WHO_AM_I = 0x70`).
6. Window sizes and thresholds are configurable per call.

## Units

| Signal | Unit used here | Notes |
|---|---|---|
| Heart rate | `BPM` | Firmware estimate, **not** validated against a reference |
| GSR | `ADC counts (uncalibrated)` | Raw 12-bit ADC; **not** microsiemens |
| Accelerometer | `m/s^2 (provisional)` | Scaling unconfirmed |
| Gyroscope | `rad/s (provisional)` | Scaling unconfirmed |
| Relative change | `fraction` | `(window - baseline) / baseline` |
| GSR slope | `ADC counts/s` | Least-squares slope vs device time |
| Fractions / counts | `fraction` / `samples` | Coverage, availability, rails |

## Window model

- Readings are split into contiguous, non-overlapping windows
  (`compute_windows(..., window_size=...)`, default `FEATURES.window_size`).
- A trailing shorter window is kept, not dropped, so no raw data is hidden.
- A baseline can be supplied (`baseline_readings=...`); a single GSR baseline is
  derived from it (robust median) and applied to every window.

## Feature groups

### Heart rate (`HeartRateFeatures`)

Computed only from valid beats: `bpm` finite, `> 0`, within plausibility range,
and not flagged `bpm_unavailable`/`missing:bpm`/`non_finite:bpm`.

| Feature | Meaning |
|---|---|
| `hr_valid_beat_count` | Number of usable beats in the window |
| `hr_valid_beat_fraction` | usable beats / window samples |
| `hr_median_bpm`, `hr_mean_bpm`, `hr_min_bpm`, `hr_max_bpm` | BPM statistics |
| `hr_std_bpm` | Sample standard deviation of BPM |

Flags: `bpm_firmware_estimate_unvalidated` (always),
`low_beat_coverage` (coverage below `min_hr_valid_fraction`, `reliable=False`),
`movement_contamination` (accel variability suggests movement, `reliable=False`),
`insufficient_samples` (too few usable beats → unavailable).

### GSR (`GsrFeatures`)

Railed ADC samples (`gsr_adc_rail_low`/`gsr_adc_rail_high`) are excluded from
statistics and reported by fraction.

| Feature | Meaning |
|---|---|
| `gsr_baseline_adc` | Robust baseline (median) from the baseline window |
| `gsr_median_adc`, `gsr_mean_adc`, `gsr_min_adc`, `gsr_max_adc` | ADC statistics |
| `gsr_std_adc` | Sample standard deviation |
| `gsr_delta_adc` | window median − baseline |
| `gsr_relative_change` | `(window median − baseline) / baseline` |
| `gsr_slope_adc_per_s` | Least-squares slope vs device time |
| `gsr_rail_low_fraction`, `gsr_rail_high_fraction` | Railled-sample fractions |

Flags: `gsr_adc_uncalibrated` (always), `gsr_rail_excluded` (rails seen),
`insufficient_samples`, `no_baseline` (no baseline supplied),
`baseline_zero` (relative change undefined), `movement_contamination`.
`reliable=False` when rail fraction exceeds `max_rail_fraction` or movement is high.

### Accelerometer (`AccelFeatures`)

Uses the stored `accel_magnitude`; if it is missing or inconsistent, the
magnitude is derived from `ax/ay/az` (`accel_magnitude_derived`).

| Feature | Meaning |
|---|---|
| `accel_magnitude_mean` | Mean vector magnitude (gravity proxy when still) |
| `accel_magnitude_std` | Variability (movement) |
| `accel_magnitude_min`, `accel_magnitude_max` | Range |
| `accel_movement_detected` | `1.0` when std exceeds `movement_std_threshold` |

Flags: `motion_sensor_scale_unverified` (always, `provisional=True`),
`accel_magnitude_derived`, `movement_high`.

### Gyroscope (`GyroFeatures`)

Magnitude is `sqrt(gx² + gy² + gz²)`.

| Feature | Meaning |
|---|---|
| `gyro_magnitude_mean` | Mean angular-velocity magnitude |
| `gyro_magnitude_std` | Variability |
| `gyro_magnitude_max` | Peak |

Flags: `motion_sensor_scale_unverified` (always, `provisional=True`).

### Signal-quality summary (`WindowQualitySummary`)

Built by re-running Phase 2 `assess_readings` on the window, so feature
availability is consistent with the quality layer.

| Field | Meaning |
|---|---|
| `missing_fraction` | Fraction of readings with any `missing:<field>` flag |
| `bpm_availability`, `gsr_availability`, `accel_availability`, `gyro_availability` | Fraction of readings where the sensor's fields are present |
| `stale_count` | Readings flagged `stale_data` |
| `time_reset_count` | Readings flagged `time_ms_reset` |
| `movement_contaminated` | Accel variability above threshold |
| `flags` | `movement_contamination` when contaminated |

## Configuration

Defaults (see `FEATURES` in `app/config.py`); overridable per call with
`config={...}`. Quality thresholds are taken from `QUALITY` (Phase 2) so motion
detection stays consistent.

| Key | Default | Meaning |
|---|---|---|
| `window_size` | 50 | Samples per feature window |
| `min_samples` | 3 | Minimum usable samples to compute a feature |
| `min_hr_valid_fraction` | 0.5 | Beat coverage below this → `low_beat_coverage` |
| `max_rail_fraction` | 0.2 | Rail fraction above this → GSR `reliable=False` |
| `movement_std_threshold` | 0.5 | Accel-magnitude std above which a window is moving |
| `version` | `features-v1` | Recorded with every window |

## API

```python
from app.processing import compute_windows, load_raw_readings

readings = load_raw_readings("data/raw/<session>.csv")
windows = compute_windows(readings, window_size=50, baseline_readings=readings[:50])
for w in windows:
    print(w.meta.window_index, w.heart_rate.median_bpm.value, w.flags)
```

Individual groups can be computed directly with
`compute_heart_rate_features`, `compute_gsr_features`, `compute_gsr_baseline`,
`compute_accel_features`, `compute_gyro_features`, and
`summarize_window_quality`. Each accepts optional `quality=` (Phase 2
`ReadingQuality` objects), `limits=`, and `config=` overrides.

## CLI

```bash
# Writes <input>.features.csv next to the raw file; raw input is untouched
python -m app.processing.features_cli --input data/raw/<session>.csv --window-size 50
```

Output columns are listed in `WINDOW_FEATURE_COLUMNS` (window metadata, all
feature values, quality summary, `flags`, `feature_version`).

## Known limitations

- Feature thresholds are engineering defaults, not validated physiological
  values; the motion chip identity and scales are unconfirmed.
- The firmware `bpm` estimate is not ground truth and is unvalidated.
- GSR remains in raw ADC counts until the module is electrically characterized.
- Baselines here are within-session only; per-person baseline collection and
  versioning are not implemented.
- Flat-line detection and sliding/overlapping windows are not yet implemented.
