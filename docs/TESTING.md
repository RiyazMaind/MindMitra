# Testing and Evaluation Plan

`pytest tests/ -v` is the verification command. The repository has no lint/type-check configuration; do not claim lint/type checks were run.

## Test layers

### Unit tests
- CSV parser: valid rows, wrong field count, malformed numbers, NaN/Inf, startup text.
- Range and quality checks: missing values, ADC rails, stale samples, invalid BPM.
- Feature calculations: known synthetic windows, edge cases, zero-vs-unavailable.
- Activity catalogue: configurable needs/categories, filtering, duration fit, validation.
- Recommendation (Phase A): need/time/preference filters, deterministic output, fallback, versioned method/reason.
- Response analysis: subjective scoring, signed physiological deltas, movement/quality gating, window immutability.
- Personalization (Phase B): minimum-observation gate, shrink-to-prior, reliable-physiology-only counting, missing-feedback handling, per-need separation.
- Database: schema creation, idempotent additive migrations that preserve data, session/recommendation/response logging, profile reload.

### Integration tests
- Serial/file stream → parser → raw CSV storage.
- Raw CSV → quality checks → feature windows (raw file unchanged).
- Stored feature windows → response analysis → response record.
- Response record → personalization update → adjusted recommendation.
- CSV/report export can be re-imported with documented units.

### Hardware tests
- I²C scan and sensor availability.
- Continuous stream test for 2–5 minutes.
- PPG contact and manual pulse comparison.
- GSR rail/saturation and contact consistency checks.
- Motion orientations and stationary gravity sanity check.
- Missing/disconnected sensor and ESP32 reset handling.
- Record board/module identifiers and firmware version.

**First bench run (2026-10-26, one ESP32-S3 on COM6):** flashed firmware
`esp32-s3-mindmitra-0.1.0` / contract `esp32-11field-v1`; all three sensors
initialised; `SerialCapture` consumed 125 readings in 5 s with no transport
error. A 180 s capture yielded 4502 accepted rows, 0
rejected/wrong-field/malformed rows, one 576 ms device-time gap, and a
byte-for-byte header match. Quality: 47.2% passing; `bpm_unavailable`
1501 rows, `gsr_adc_rail_low` 1309 rows; 84/91 motion windows passed.
**Open:** manual pulse comparison, GSR contact/baseline stability, exact
motion chip/scales, and repetition on other boards. Recording + manifest:
`data/raw/session-20261026T085429-8b0679ad.csv` /
`.manifest.json`; checked-in excerpt:
`tests/fixtures/esp32_s3_mindmitra_real_20261026.csv`.

## Evaluation metrics

- Valid-row percentage and dropped-row count.
- Sensor uptime and number of reconnects/resets.
- PPG beat-detection coverage and error against a reference where available.
- Percentage of GSR samples at ADC rails; within-session variability.
- Motion sanity-check error and artifact-flag rate.
- Percentage of pre/post windows accepted as comparable.
- Activity acceptance/completion rate.
- Distribution of subjective feedback and reliable physiological response, by activity and individual, with sample counts.
- Comparison of personalized recommendations against a non-personalized baseline.

## Controlled activity protocol

For each evaluation session, document consent/assent as appropriate, anonymous participant ID, sensor placement, selected need, activity, duration, and relevant context. Capture pre- and post-activity windows using the same quality rules. Keep subjective feedback and physiological response separate, and avoid claims of causal effectiveness from uncontrolled before/after changes.

The consented pilot follows [PILOT_PROTOCOL.md](PILOT_PROTOCOL.md): consent status `granted` or `withdrawn`, device capture only, and weekly counts from `python -m app.pilot`. Those counts are coverage, not effectiveness.

## Definition of done for a phase

A phase is complete only when code, tests, sample output, known limitations, and reproducible run instructions are recorded. A successful compile alone does not prove the sensor measurements are valid or that an activity helped.
