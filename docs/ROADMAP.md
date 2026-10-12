# Implementation Roadmap

## Phase 1 — Bench hardware validation
**Status: In progress.**

- [x] ESP32 sees MAX30102 at `0x57`.
- [x] Motion module responds at `0x68` and direct-register readings are available.
- [x] Combined CSV stream includes MAX30102, BPM estimate, GSR ADC, and motion fields.
- [ ] Confirm exact motion-chip identity and validate scale factors (`WHO_AM_I` currently `0x70`).
- [ ] Validate PPG heart-rate estimate against a reference/manual count.
- [ ] Validate GSR electrical range and baseline stability.

## Phase 2 — Laptop communication
- [x] Implement Python serial collector.
- [x] Add host receive timestamp and session ID.
- [x] Save raw CSV without losing malformed-line diagnostics.
- [x] Add sample fixture and parser tests.

**Exit criteria:** a repeatable 2–5 minute collection with known dropped-row count and reproducible file format.

> Software pipeline implemented in `app/sensors/` (contract, parser, sources, storage, collector, CLI). The exit criteria still require a run against real ESP32 hardware.


## Phase 3 — Signal processing
- [ ] Validate values, units, missing data, and rail conditions.
- [ ] Add PPG signal-quality and beat-validity checks.
- [ ] Add GSR baseline-relative features.
- [ ] Add movement/artifact features.
- [ ] Add per-person baseline collection and versioning.

## Phase 4 — Local storage and dashboard
- [ ] Add SQLite repositories/migrations.
- [ ] Show sensor availability, live values, quality, and session status.
- [ ] Show history and export CSV.

## Phase 5 — State estimation
- [ ] Implement explainable rules and `INSUFFICIENT_DATA` state.
- [ ] Unit-test all thresholds and edge cases.
- [ ] Document baseline and state algorithm versions.

## Phase 6 — Activity and recommendation engine
- [ ] Create an activity catalogue.
- [ ] Add available-time and context inputs.
- [ ] Return activity, duration, reason, and quality status.
- [ ] Add optional activity timer/instructions.

## Phase 7 — Closed-loop evaluation
- [ ] Capture pre/post feature windows.
- [ ] Record acceptance/completion.
- [ ] Calculate a documented response score.
- [ ] Display activity response history.

## Phase 8 — Personalization
- [ ] Estimate per-person activity responses with minimum sample counts.
- [ ] Compare personalized recommendations with a non-personalized baseline.
- [ ] Investigate ML only after adequate validated data exists.

## Phase 9 — Context features and wearable iteration
- [ ] Sitting/session-duration reminders.
- [ ] Screen-break and user-confirmed hydration reminders.
- [ ] BLE, battery, vibration, enclosure, and wrist-placement evaluation.

## Phase 10 — Final evaluation
- [ ] Define protocol and metrics.
- [ ] Run repeatable tests.
- [ ] Report limitations, data quality, and results honestly.

Do not mark a phase complete solely because a UI exists or a script runs; use the exit criteria and record evidence.
