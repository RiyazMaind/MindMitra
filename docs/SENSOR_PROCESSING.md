# Sensor Processing and Feature Plan

## Principles

1. Keep raw readings immutable.
2. Separate sensor availability from signal quality.
3. Calculate features over windows instead of making state decisions from one sample.
4. Use motion information to flag possible PPG artifacts.
5. Establish a personal baseline only from adequate-quality observations.
6. Never treat heart rate or GSR alone as a direct measurement of psychological stress.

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

## Window features (initial proposals)

Feature extraction should be implemented only after data validation:

- PPG: valid-beat count, median BPM, BPM variability, signal-quality score.
- GSR: median ADC, baseline-relative delta, slope, variability, rail/saturation flag.
- Motion: acceleration magnitude mean/std, motion-event flag, gyroscope magnitude mean/std.
- Quality: missing fraction, stale-data flag, sensor availability, movement contamination flag.

## Baseline

- Collect a quiet, comfortable baseline across multiple short windows.
- Exclude poor-quality windows and strong-motion intervals.
- Store baseline version, time, number of accepted windows, and dispersion (e.g. median and robust spread).
- Refresh cautiously; do not let a short artifact redefine the baseline.

## State output

Use a transparent output schema such as:

```json
{
  "state": "INSUFFICIENT_DATA",
  "confidence": 0.0,
  "quality_flags": ["motion_sensor_scale_unverified"],
  "reasons": ["Not enough validated baseline data"]
}
```

Allowed initial states: `LOW`, `NORMAL`, `ELEVATED`, `INSUFFICIENT_DATA`. These describe a prototype physiological-arousal estimate, not a clinical or psychological diagnosis.
