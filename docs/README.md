# MindMitra Documentation

This folder is the project documentation source of truth for MindMitra: a wearable-assisted, personalized student wellbeing system. The student selects a need, MindMitra recommends and guides a short activity, measures the pre/post physiological response, records subjective feedback separately, and personalizes future recommendations from accumulated individual history.

MindMitra is **not** a stress classifier or a medical device. The student explicitly selects what they need help with; physiology is measured to describe a response, not to diagnose a mental state.

## Read in this order

1. [Project Overview](PROJECT_OVERVIEW.md) — goals, scope, and what the project does not claim.
2. [Architecture](ARCHITECTURE.md) — hardware-to-software data flow and software boundaries.
3. [Implementation Roadmap](ROADMAP.md) — phased plan from reliable serial data to closed-loop personalization.
4. [Next Steps](NEXT_STEPS.md) — the prioritized plan from here: real hardware, real sessions, honest retraining.
5. [Data Contract](DATA_CONTRACT.md) — current ESP32 CSV format and host-side record.
6. [Sensor Processing](SENSOR_PROCESSING.md) — signal-quality checks, baselines, features, and motion artifacts.
7. [Data Quality](DATA_QUALITY.md) — implemented validation/quality checks and thresholds.
8. [Windowed Features](FEATURES.md) — implemented windowed feature extraction, units, and flags.
9. [Movement and Study Sessions](MOVEMENT_SESSION.md) — rolling-window movement classification, study-session timer, and break reminders.
10. [Recommendation Engine](RECOMMENDATION_ENGINE.md) — needs, activity catalogue, Phase A rules, response analysis, Phase B personalization, Model 2 (Phase C) blending.
11. [Data Model](DATA_MODEL.md) — SQLite schema, migrations, and session logging.
12. [Testing and Evaluation](TESTING.md) — unit, integration, hardware, and controlled evaluation.
13. [Safety, Privacy, and Ethics](SAFETY_PRIVACY.md) — limitations and data minimization.
14. [Consented pilot protocol](PILOT_PROTOCOL.md) — who takes part, what a session stores, retention, and withdrawal. Collection has not started.
15. [Development Setup](DEVELOPMENT_SETUP.md) — Python workflow and hardware setup.
16. [Architecture Decisions](DECISIONS.md) — decisions and assumptions to keep explicit.

## Current prototype status

- ESP32-S3 streams combined CSV data over USB serial.
- MAX30102 responds at I²C address `0x57`; IR samples and an estimated BPM are being printed.
- The motion module responds at I²C address `0x68`. Its `WHO_AM_I` register returns `0x70`, not the standard MPU6050 value, so the exact chip and conversion scales remain unconfirmed. Direct-register readings use provisional MPU6050-compatible assumptions.
- GSR analog readings are available on GPIO 4; stability and electrical range still need validation.
- Python serial collection, data-quality/validation checks, and windowed feature extraction are implemented and tested.
- The activity catalogue, Phase A rule-based recommendation, pre/post response analysis (subjective separate from physiological), Phase B per-student personalization, the SQLite schema/migrations/session logging, and the local dashboard are implemented and tested.
- Rolling-window movement classification (`app/processing/movement.py`) and the study-session timer with once-per-interval break reminders (`app/dashboard/study_session.py`, `app/dashboard/activity_tracker.py`) are implemented and tested with simulated streams; thresholds are provisional pending hardware calibration (docs/MOVEMENT_SESSION.md). Brief typing/wrist movement never resets the session; only confirmed sustained activity does. This is motion classification only - posture is never confirmed from the wrist sensor.
- The Streamlit dashboard (`app/dashboard/app.py`) is a live readout of the raw device stream plus the activity banner (steps, movement state, sensor status, study-session clock and break reminder); the port/baud come from `app.config.ESP32` and can be overridden with `MINDMITRA_PORT`/`MINDMITRA_BAUD`, and a sidebar selects the data source (real serial or simulator demo scenes, including "Typing at a desk"). The UI-free closed-loop orchestration remains in `app/dashboard/service.py`. Serial parsing has now been verified on one physical ESP32-S3 (2026-10-26), in addition to the fake-port unit tests.
- Reference firmware (`firmware/esp32_s3_mindmitra/`) streams the documented 11-field contract at 115200 baud / ~25 Hz with a `#`-prefixed diagnostics channel. It was flashed to one physical ESP32-S3 and consumed end-to-end by `SerialCapture`; its real output is covered by `tests/test_firmware_output.py` (`esp32_s3_mindmitra_real_20261026.csv`). PPG-vs-reference, GSR stability, and exact motion scales remain open.
- Per-student baselines, BLE, and hardware validation of Model 1 remain planned. Phase C is implemented as **Model 2**, an activity-helpfulness predictor (`app/advisor/`, `model_training/train_model2.py`) that re-ranks need-fitting recommendations using the Model 1 sensor-pattern category plus the student's own history — currently trained on **synthetic** interaction data, with the state treated as context only. MindMitra does not estimate a "stress state"; there is no stress classifier in the codebase.

## Documentation rules

- Distinguish implemented, tested, planned, and experimental features.
- Do not infer psychological stress or a clinical condition from heart rate or GSR.
- The student selects the need; physiology is never used to guess it.
- Use individual baselines, signal-quality checks, and motion-artifact checks.
- Preserve raw data separately from processed features and recommendation outcomes.
- Keep subjective wellbeing feedback distinct from sensor-based measurements.
- Keep sensor units, sampling assumptions, and firmware/software versions recorded with experiments.
- Use consistent terminology: *student-selected need*, *recommendation*, *guided activity*, *pre/post measurement*, *response analysis*, *personalization*.
