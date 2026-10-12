# Testing and Evaluation Plan

## Test layers

### Unit tests
- CSV parser: valid rows, wrong field count, malformed numbers, NaN/Inf, startup text.
- Range and quality checks: missing values, ADC rails, stale samples, invalid BPM.
- Feature calculations: known synthetic windows and edge cases.
- Baseline calculation: accepted/rejected windows and insufficient data.
- State rules: low-quality input must return `INSUFFICIENT_DATA`.
- Recommendation scoring: time fit, context fit, history unavailable, safety exclusion.
- Response score: deterministic examples and versioned calculation.

### Integration tests
- Serial stream → parser → raw storage.
- Stored readings → feature windows.
- Feature windows → baseline/state output.
- State/context/history → recommendation.
- Activity completion → post-window → response record.
- CSV export can be re-imported with documented units.

### Hardware tests
- I²C scan and sensor availability.
- Continuous stream test for 2–5 minutes.
- PPG contact and manual pulse comparison.
- GSR rail/saturation and contact consistency checks.
- Motion orientations and stationary gravity sanity check.
- Missing/disconnected sensor and ESP32 reset handling.
- Record board/module identifiers and firmware version.

## Evaluation metrics

- Valid-row percentage and dropped-row count.
- Sensor uptime and number of reconnects/resets.
- PPG beat-detection coverage and error against a reference where available.
- Percentage of GSR samples at ADC rails; within-session variability.
- Motion sanity-check error and artifact-flag rate.
- Percentage of windows accepted for analysis.
- Activity acceptance/completion rate.
- Response score distribution by activity and individual, with sample counts.
- Comparison against a non-personalized baseline.

## Controlled activity protocol

For each evaluation session, document consent/assent as appropriate, anonymous participant ID, sensor placement, activity, duration, and relevant context. Capture pre- and post-activity windows using the same quality rules. Avoid claims of causal effectiveness from uncontrolled before/after changes.

## Definition of done for a phase

A phase is complete only when code, tests, sample output, known limitations, and reproducible run instructions are recorded. A successful compile alone does not prove the sensor measurements are valid.
