# Sensor Processing and Feature Plan

## Principles

1. Keep raw readings immutable.
2. Separate sensor availability from signal quality.
3. Calculate features over windows instead of making decisions from one sample.
4. Use motion information to flag possible PPG artifacts.
5. Establish a personal baseline only from adequate-quality observations, and use it only to make pre/post windows **comparable**.
6. Never treat heart rate or GSR alone as a direct measurement of psychological stress, and never infer a student's need from physiology.

## MAX30102 / PPG

- Preserve the raw IR stream.
- Track contact/low-signal status and whether beat detection is producing plausible intervals.
- Calculate window-level heart-rate summaries only when enough valid beats exist.
- Mark estimates as low quality when readings are unstable, beat intervals are implausible, or movement is high.
- Validate estimates with a manual pulse count or suitable reference. The current firmware BPM output is not automatically ground truth.

## GSR / EDA

- Keep raw ADC counts until the module is electrically and empirically characterized.
- Verify output voltage is within ESP32-S3 input limits.
- Record electrode location, contact method, and session setup.
- Check for rail values (near 0 or 4095), sudden jumps, flat lines, and missing readings.
- Derive baseline-relative change and response features only after stability checks.
- Do not call ADC counts microsiemens unless a valid calibration converts them to conductance units.

## Motion sensor

- Use movement magnitude and variability to identify movement windows and potential PPG contamination.
- Estimate stationary gravity magnitude as a sanity check; expected magnitude is near 9.81 m/s² when stationary.
- Estimate gyroscope bias during a stationary calibration window.
- Current board identity is unresolved (`WHO_AM_I = 0x70`), so register map and scales are provisional. Confirm exact chip/configuration before using these values as validated physical units.
- Live-stream movement classification (rolling-window states, study-session timer, break reminders) is implemented separately in `app/processing/movement.py`; see docs/MOVEMENT_SESSION.md for its algorithm, thresholds, and calibration needs. It consumes the same accelerometer/gyroscope fields and is deliberately kept out of stress/arousal scoring.

## Window features (implemented)

Implemented in `app/processing/features.py` (see docs/FEATURES.md):

- PPG: valid-beat count and fraction, median/mean/min/max BPM, BPM variability, signal-quality flags.
- GSR: median/mean/min/max ADC, robust baseline, baseline-relative delta, slope, variability, rail fractions.
- Motion: acceleration magnitude mean/std/min/max, movement flag, gyroscope magnitude mean/std/max.
- Quality: missing fraction, per-sensor availability, stale/time-reset counts, movement-contamination flag.

## Baseline

- Collect a quiet, comfortable baseline across multiple short windows.
- Exclude poor-quality windows and strong-motion intervals.
- Store baseline version, time, number of accepted windows, and dispersion (e.g. median and robust spread).
- Refresh cautiously; do not let a short artifact redefine the baseline.
- Within-session baselines are supported today (`baseline_readings` / `baseline_adc` in the feature layer). Per-student baseline storage and versioning are planned (`app/baseline/`).

## Comparison for response analysis

There is **no physiological-arousal state and no stress classification**. Instead, response analysis (`app/response/`) compares a pre-activity window with a comparable post-activity window and reports signed change features:

```json
{
  "hr_median_delta": -10.0,
  "gsr_relative_change_delta": -0.1,
  "physiological_reliable": true,
  "physiological_score": 0.75,
  "flags": ["heuristic_direction_lower_is_positive"]
}
```

- Windows are only comparable when both have enough samples and neither is movement-contaminated.
- The physiological score is a heuristic indicator whose direction (lower arousal-proxy is treated as positive) is flagged explicitly; it is an observation, not proof of effectiveness.
- Subjective feedback is stored separately from these physiological features.

Motion values remain provisional (`motion_sensor_scale_unverified`) until the chip identity and scale factors are confirmed.
