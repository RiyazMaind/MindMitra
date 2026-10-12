# Architecture Decisions and Open Questions

Record decisions here when they change the project's direction. Include date, status, context, and consequences.

## D-001 — Laptop-first processing
**Status:** Accepted for initial prototype.

Process sensor data on the laptop before moving inference into the wearable. This keeps iteration and debugging manageable.

## D-002 — USB serial first, BLE later
**Status:** Accepted for development.

USB is the initial transport. BLE is a later phase after serial ingestion and processing are stable. Transport is isolated behind `app.sensors.sources.ReadingSource` so USB can be replaced without touching the parser or storage.

## D-003 — Rules before machine learning
**Status:** Accepted.

Begin with explainable rules, then shrink-to-prior personalization. Evaluate data quality and collect sufficient repeated activity-response observations before experimenting with ML or contextual bandits (Phase C).

## D-004 — Raw data is preserved
**Status:** Accepted.

Raw sensor values are stored separately from derived features, recommendations, and response scores. Feature and scoring algorithms are versioned and recorded with every output. The database never rewrites or deletes traffic raw data.

## D-005 — No stress classification; wellbeing support only
**Status:** Accepted.

MindMitra does not estimate a physiological-arousal state, does not detect stress, and does not classify students into stress categories. Output is a wellbeing suggestion and a descriptive response, not a diagnosis. Any residual code in `app/state/` is retained only for backward-compatible imports; if reused it must stay non-diagnostic signal-quality screening.

## D-006 — Motion sensor identity unresolved
**Status:** Open.

The module is labelled MPU-6050 / HW-123E, responds at I²C `0x68`, and returns `WHO_AM_I = 0x70`. Direct-register readings use MPU6050-compatible assumptions, but the exact silicon, register map, and scales are not confirmed. Avoid claiming validated motion units until identified and calibrated.

## D-007 — GSR calibration unresolved
**Status:** Open.

Current firmware reports ADC counts on GPIO 4. Electrical range, electrode setup, baseline stability, and any conversion to conductance units must be validated before interpreting the values.

## D-008 — Current heart-rate estimate requires validation
**Status:** Open.

The firmware outputs beat-derived BPM estimates from MAX30102 IR samples. Compare against a reference/manual pulse count and add quality flags before relying on the values.

## D-009 — Student-selected need is the primary input
**Status:** Accepted.

The student explicitly selects what they need help with (relaxation, focus, restless, tiredness, break), plus available time. Needs and activity categories are configurable (`app.config`). The recommendation engine never infers a need from physiology.

## D-010 — Subjective feedback and physiological response are separate outcomes
**Status:** Accepted.

Subjective feedback and sensor-derived response are computed and stored in separate fields (`activity_responses`). A physiological change is an observation, not proof the activity caused an improvement. Personalization counts a physiological observation only when the sensor windows are reliable.

## D-011 — Raw readings stay in CSV; SQLite stores structured records
**Status:** Accepted.

Raw readings remain in `data/raw/<session_id>.csv` (with sampling-rate metadata on the session). SQLite stores students, sessions, activity outcomes, recommendations, feature windows, and links to raw files — it does not duplicate every reading. This keeps the prototype lightweight and preserves the existing ingestion design.

## D-012 — Additive, versioned migrations
**Status:** Accepted.

Schema changes are appended to `app.database.schema.MIGRATIONS` and tracked with `PRAGMA user_version`. Migrations are additive; existing tables and data are never dropped or reset. Released migrations are not edited.

## D-013 — Personalization shrinks toward a neutral prior
**Status:** Accepted.

Per-student activity scores are shrunk toward a neutral prior with a minimum-observation gate, so a single session cannot dominate and unreliable sensor windows are ignored. This avoids overfitting and keeps recommendations explainable.

## D-014 — WESAD is separate from the recommender
**Status:** Accepted.

WESAD may be used for isolated signal-processing experiments. It must not be described as training MindMitra's personalized activity recommender, which is based on MindMitra's own activity-response data.

## D-015 — The dashboard is a thin Streamlit client over SQLite
**Status:** Accepted.

The first dashboard is a local Streamlit app (`app/dashboard/app.py`) that reads and writes the SQLite database directly through `app.database.Database`; no separate backend or streaming layer is introduced. All session orchestration lives in a UI-free service (`app/dashboard/service.py`) that reuses the existing recommendation, response, and personalization modules, so it is unit-testable without Streamlit. The UI holds no recommendation or analysis logic. Because Streamlit is the only added runtime dependency and the simulator drives capture, no hardware is required. Simulated readings are mapped onto the versioned ESP32 contract by `app.sensors.simulated` so the same quality/feature layers run either way.

## Open implementation choices

- Final API/CLI boundaries for a session orchestration loop.
- Exact pre/post window lengths after initial data collection.
- Per-student baseline update policy and minimum acceptable data quality.
- The exact Phase C model choice and its offline evaluation protocol.
- BLE and wearable power architecture after the laptop-first pipeline is stable.
