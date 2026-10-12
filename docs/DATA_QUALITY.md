# Sensor Data Quality and Validation

This document describes the implemented Phase 2 quality layer:
`app/processing/quality.py` (exported from `app.processing`).

## Purpose and scope

The quality layer **annotates** readings after ingestion. It never mutates,
corrects, or drops raw data — raw sessions remain the source of truth.
Checks are separated so downstream code can decide what to accept.

Implemented checks:

| Area | Check | Flags |
|---|---|---|
| Availability | `check_non_finite` | `non_finite:<field>` |
| Availability | `check_missing` | `missing:<field>` |
| Beat validity | `check_beat_validity` | `bpm_unavailable` |
| Implausible ranges | `check_ranges` | `bpm_out_of_range`, `ir_out_of_range`, `gsr_adc_out_of_range`, `<axis>_out_of_range`, `accel_magnitude_out_of_range` |
| GSR rails | `check_gsr_rails` | `gsr_adc_rail_low`, `gsr_adc_rail_high` |
| Motion consistency | `check_accel_magnitude_consistency` | `accel_magnitude_inconsistent` |
| Stale data | `check_staleness` | `stale_data`, `time_ms_reset` |
| Motion window | `check_motion_window` | `movement_high`, `gravity_sanity_failed`, `gyro_bias_suspected`, `insufficient_motion_samples` |

Deliberately **out of scope**:
- physiological interpretation (no stress/arousal state, no diagnosis);
- feature extraction and baselines (window means/medians, GSR baseline deltas);
- recommendations;
- unit calibration (motion scales remain provisional — see caveats).

## Design principles

1. Raw readings are immutable; checks return new `CheckOutcome` objects.
2. Sensor availability (missing/non-finite) is separate from signal quality
   (ranges, motion).
3. A flagged reading is reported, not dropped or silently corrected.
4. Thresholds live in `app/config.py` under `QUALITY` and can be overridden
   per call (`limits=...`), which tests use.
5. Ranges are plausibility limits, not physiological claims.

## Thresholds

Defaults (see `QUALITY` in `app/config.py`):

| Key | Default | Meaning |
|---|---|---|
| `bpm_min` / `bpm_max` | 20 / 220 | BPM plausibility (0 = no beat; handled by beat validity) |
| `ir_min` / `ir_max` | 0 / 262143 | MAX30102 18-bit IR sample |
| `gsr_adc_min` / `gsr_adc_max` | 0 / 4095 | 12-bit ADC nominal range |
| `gsr_rail_margin` | 32 | ADC counts from a rail that count as saturation |
| `accel_axis_max` | 39.2 | per-axis acceleration limit (4 g, provisional) |
| `gyro_axis_max` | 8.0 | per-axis angular-velocity limit (provisional) |
| `accel_magnitude_max` | 49.05 | vector magnitude limit (5 g, provisional) |
| `accel_magnitude_tolerance` | 0.5 | allowed mismatch vs `sqrt(ax²+ay²+az²)` |
| `gravity_reference` | 9.81 | expected stationary gravity magnitude (m/s²) |
| `gravity_min` / `gravity_max` | 9.0 / 10.5 | stationary sanity bounds |
| `gravity_deviation_tolerance` | 0.5 | deviation from reference used in detail |
| `stale_gap_ms` | 1000 | device `time_ms` gap considered stale |
| `motion_window_size` | 50 | samples per motion window |
| `movement_std_threshold` | 0.5 | accel-magnitude std above which a window is "moving" |
| `gyro_still_bias_max` | 0.3 | mean gyro magnitude flagged while still (rad/s) |
| `min_motion_samples` | 5 | minimum usable samples for a motion window |

## Data model

- `CheckOutcome(name, passed, flags, detail)` — one named check.
- `ReadingQuality(session_id, received_at_utc, time_ms, checks)` — per
  reading; `.passed` and `.flags` aggregate the checks.
- `MotionQuality(start_time_ms, end_time_ms, checks)` — per motion window.
- `StreamQuality(readings, motion_windows)` — result of `assess_readings`.

## API

```python
from app.processing import assess_reading, assess_readings, load_raw_readings

quality = assess_readings(load_raw_readings("data/raw/<session>.csv"))
for r in quality.readings:
    if not r.passed:
        print(r.time_ms, r.flags)
```

`assess_reading(reading, previous=...)` runs every per-reading check
(staleness compares the previous reading's `time_ms`).
`assess_readings(..., window_size=...)` also produces motion windows.

## CLI

```bash
# Writes <input>.quality.csv next to the raw file; raw input is untouched
python -m app.processing.quality_cli --input data/raw/<session>.csv
```

Output columns: `session_id, received_at_utc, time_ms, passed, flags,
failing_checks`.

## Known limitations

- Range and gravity limits are provisional; the motion chip identity and
  scale factors are unconfirmed (`WHO_AM_I = 0x70`). Motion flags should be
  treated as screening hints, not validated physical measurements.
- `bpm` from firmware is unvalidated against a reference pulse count.
- Staleness uses the device `time_ms` only; it cannot detect a stuck sensor
  that keeps emitting constant values at a normal rate (flat-line detection
  is not yet implemented).
- Motion windows are contiguous chunks; no overlap/sliding or event
  segmentation yet.
- No physiological state, baseline, or recommendation logic is included.
