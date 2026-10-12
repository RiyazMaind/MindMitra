# Architecture Decisions and Open Questions

Record decisions here when they change the project's direction. Include date, status, context, and consequences.

## D-001 — Laptop-first processing
**Status:** Accepted for initial prototype.

Process sensor data on the laptop before moving inference into the wearable. This keeps iteration and debugging manageable.

## D-002 — USB serial first, BLE later
**Status:** Accepted for development.

USB is the initial transport. BLE is a later phase after serial ingestion and processing are stable.

## D-003 — Rules before machine learning
**Status:** Accepted.

Begin with explainable rules and personal baselines. Evaluate data quality and collect sufficient repeated observations before experimenting with ML or contextual bandits.

## D-004 — Raw data is preserved
**Status:** Accepted.

Store raw sensor values separately from derived features, states, recommendations, and response scores. Version feature and scoring algorithms.

## D-005 — Non-clinical output
**Status:** Accepted.

Describe output as a physiological-arousal estimate or wellbeing prompt, not a diagnosis of stress or a mental-health condition.

## D-006 — Motion sensor identity unresolved
**Status:** Open.

The module is labelled MPU-6050 / HW-123E, responds at I²C `0x68`, and returns `WHO_AM_I = 0x70`. Direct-register readings are available using MPU6050-compatible assumptions, but the exact silicon, register map, and scales are not confirmed. Avoid claiming validated motion units until identified and calibrated.

## D-007 — GSR calibration unresolved
**Status:** Open.

Current firmware reports ADC counts on GPIO 4. Electrical range, electrode setup, baseline stability, and any conversion to conductance units must be validated before interpreting the values.

## D-008 — Current heart-rate estimate requires validation
**Status:** Open.

The firmware outputs beat-derived BPM estimates from MAX30102 IR samples. Compare against a reference/manual pulse count and add quality flags before relying on the values.

## Open implementation choices

- Final backend module/API boundaries.
- Whether the first dashboard reads a local SQLite database or a local streaming API.
- Exact session/window lengths after initial data collection.
- Baseline update policy and minimum acceptable data quality.
- Response-score definition and evaluation protocol.
- BLE and wearable power architecture after the laptop-first pipeline is stable.
