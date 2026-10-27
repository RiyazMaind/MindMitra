# Implementation Roadmap

The roadmap follows the closed loop: **Student Input → Pre-Measurement → Recommendation → Guided Activity → Post-Measurement → Response Analysis → Personalization → Improved Recommendations.**

Status legend: `[x]` implemented and tested, `[~]` partially implemented / bench-only, `[ ]` planned.

## Phase 1 — Bench hardware validation
**Status: Bench-validated on one ESP32-S3 (2026-10-26); sensor-calibration items remain open.**

- [x] ESP32 sees MAX30102 at `0x57`.
- [x] Motion module responds at `0x68` and direct-register readings are available.
- [x] Combined CSV stream includes MAX30102, BPM estimate, GSR ADC, and motion fields.
- [x] Reference firmware emits the documented 11-field contract over USB serial (`firmware/esp32_s3_mindmitra/`).
- [~] Confirm exact motion-chip identity and validate scale factors (`WHO_AM_I = 0x70` confirmed live; MPU6500/MPU9250-family, exact chip and scales still open).
- [ ] Validate PPG heart-rate estimate against a reference/manual count.
- [~] Validate GSR electrical range and baseline stability (range 0–1763 measured; 29.1% rail-low and baseline drifted 325 → 694, so not stable yet).
- [x] Flash the firmware and confirm all sensors on the physical board (arduino-cli flash hash-verified; MAX30102, MPU6050 and GSR all initialised).

> First real capture (180 s): 4502 accepted rows, 0 rejected/wrong-field/malformed, one 576 ms device-time gap, header byte-for-byte identical to the contract. Quality: 47.2% of readings passed; failures were `bpm_unavailable` and `gsr_adc_rail_low` only. See [NEXT_STEPS.md](NEXT_STEPS.md) Step 1 and `data/raw/session-20261026T085429-8b0679ad.csv.manifest.json`.

## Phase 2 — Laptop communication
- [x] Implement Python serial collector.
- [x] Add host receive timestamp and session ID.
- [x] Save raw CSV without losing malformed-line diagnostics.
- [x] Add sample fixture and parser tests.
- [x] Add a firmware-output fixture and integration tests exercising the real parser/collector (`tests/test_firmware_output.py`).

**Exit criteria:** met on 2026-10-26 with a repeatable 180 s collection from a physical ESP32-S3: 4502 accepted rows, known dropped-row count (one 576 ms gap ≈ 14 samples), 0 rejected rows, and a reproducible 11-field format verified against the device.

## Phase 3 — Signal processing and features
- [x] Validate values, missing data, non-finite values, stale data, and rail conditions.
- [x] Add beat-validity and motion-sensor quality checks (movement, stationary gravity sanity, gyro bias).
- [x] Add PPG signal-quality window features.
- [x] Add GSR baseline-relative features.
- [~] Validate/confirm sensor units (`WHO_AM_I = 0x70` confirmed; motion scales remain provisional, and GSR is still raw ADC rather than calibrated conductance).
- [ ] Add per-person baseline collection and versioning.

> Quality/validation layer in `app/processing/quality.py` (docs/DATA_QUALITY.md). Windowed features in `app/processing/features.py` (docs/FEATURES.md).

## Phase 4 — Activity catalogue and student input
- [x] Configurable needs (`app.config.NEEDS`).
- [x] Configurable activity catalogue with categories, duration ranges, and safety/accessibility notes.
- [x] Available-time and preference inputs.
- [x] Guided activity timer / guidance UI (`app/activities/guide.py` expands activities into timed inhale/hold/exhale or instruction steps).

## Phase 5 — Rule-based recommendation (Phase A)
- [x] Filter activities by selected need and available time.
- [x] Transparent scoring (need/time/preference/history) with a versioned engine.
- [x] Human-readable reason and neutral fallback when data is poor or no activity matches.
- [x] Integration with the personalization profile.

## Phase 6 — Response analysis
- [x] Capture pre/post feature windows.
- [x] Compare comparable windows and flag invalid/non-comparable ones.
- [x] Record completion and duration.
- [x] Compute separate subjective and physiological outcomes with a documented method version.

## Phase 7 — Personalization (Phase B)
- [x] Per-student outcome history keyed by activity and need.
- [x] Shrink-to-prior scoring with a minimum-observation gate.
- [x] Count reliable physiological responses only; ignore missing feedback.
- [x] Persist and reload the profile (`app/database`).
- [ ] Compare personalized recommendations with a non-personalized baseline offline.

## Phase 8 — Storage and dashboard
- [x] SQLite schema with additive, versioned migrations.
- [x] Session recommendation/response/feature-window logging.
- [x] Seed the activity catalogue.
- [x] Live raw-readings dashboard (`app/dashboard/app.py`): shows the device stream exactly as received, with a sidebar selector for the data source (simulator demo scenes or real serial).
- [x] Steps counter and rolling-window movement classification with a study-session timer and once-per-interval break reminders (`app/dashboard/activity_tracker.py`, `app/processing/movement.py`, `app/dashboard/study_session.py`; docs/MOVEMENT_SESSION.md). Brief typing/wrist movement never resets the session; thresholds are provisional pending hardware calibration.
- [x] Streaming simulator source with sitting/walking/mixed/typing demo scenes (`app/sensors/sources.py`), so steps, movement states, and the study-session timer can be exercised without hardware.
- [x] UI-free closed-loop orchestration retained (`app/dashboard/service.py`).
- [x] Pluggable capture sources (`app/sensors/capture.py`): simulator and real ESP32-S3 USB serial.
- [ ] Verify `SerialCapture` against a physical ESP32-S3 end-to-end.
- [x] Guided closed-loop UI on top of the live view: self-reported feeling -> recommended activity -> timed on-screen guide -> feedback -> logged session (`app/dashboard/guided_ui.py`).
- [ ] CSV export of session history.

## Phase 9 — Context features and wearable iteration
- [x] Sitting/session-duration context (study-session timer + break reminders, docs/MOVEMENT_SESSION.md).
- [ ] Screen-break and user-confirmed hydration reminders.
- [ ] BLE transport behind the existing `ReadingSource` interface.
- [ ] Battery, vibration motor, enclosure, and wrist-placement evaluation.

## Phase 10 — Phase C and final evaluation
- [ ] Define an evaluation protocol and metrics.
- [ ] Offline-evaluate a contextual bandit / suitable recommender against the rule-based baseline once sufficient real data exists.
- [ ] Run repeatable tests and report limitations, data quality, and results honestly.

> WESAD may be used *separately* for signal-processing experiments. It must not be described as training MindMitra's personalized activity recommender.

Do not mark a phase complete solely because a UI exists or a script runs; use the exit criteria and record evidence.
