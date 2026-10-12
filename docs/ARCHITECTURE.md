# System Architecture

## High-level flow

```text
MAX30102 (PPG) ─┐
GSR / EDA ──────┼─> ESP32-S3 ──USB serial──> Python ingestion
Motion sensor ─┘                              │
                                             v
                                  Validation + quality checks
                                             │
                                             v
                                  Signal processing/features
                                             │
                                             v
                                  Personal baseline + context
                                             │
                                             v
                                  Physiological-arousal state
                                             │
                                             v
                                  Rule-based recommendation
                                             │
                                             v
                                  Activity guidance/timer
                                             │
                                             v
                                  Post-activity measurement
                                             │
                                             v
                                  Response analysis + history
                                             │
                                             └──> Personalization
```

## Layers and responsibilities

### 1. Embedded firmware
- Read sensors and emit timestamped readings.
- Keep the serial data format stable and documented.
- Report initialization failures and sensor availability explicitly.
- Avoid claiming a sensor is validated merely because it responds over I²C.

### 2. Ingestion
- Read USB serial through PySerial during the first software phase.
- Parse only valid rows, preserve original timestamps, and record malformed/dropped rows.
- Store raw values before processing.
- Later, isolate transport behind an interface so USB can be replaced by BLE.

### 3. Signal processing
- Validate ranges and missing values.
- Calculate signal-quality flags.
- Derive windowed heart-rate, GSR/EDA change, and movement features.
- Detect likely movement artifacts before using pulse-related features.
- Track units and the sensor/firmware configuration used to produce each feature.

### 4. State estimation
- Compare recent features with a personal baseline.
- Return `LOW`, `NORMAL`, `ELEVATED`, or `INSUFFICIENT_DATA` only when quality and baseline requirements are satisfied.
- Treat the state as a non-clinical physiological-arousal estimate, not a mental-health diagnosis.

### 5. Recommendation engine
- Start with transparent rules and an activity catalog.
- Consider state, available time, context, prior response history, activity variety, and safety constraints.
- Return the recommendation plus a human-readable reason.
- If data quality is poor, choose a neutral option such as a user-selected break rather than making a physiological claim.

### 6. Storage and UI
- Use SQLite locally for prototype records and CSV export for analysis.
- Show live values with quality indicators and clear units.
- Separate raw sensor data, derived features, activity sessions, and response outcomes.

## Current implementation status

The ESP32 combined serial stream is working for MAX30102, a motion module, and the GSR analog input. The Python ingestion, processing, storage, dashboard, recommendation engine, and closed-loop learning remain software work unless verified in the repository.

## Repository boundary

The existing project has a `backend/`, `frontend/`, and `docs/` structure. Keep the Python sensor/data-processing implementation in `backend/`; keep the dashboard in `frontend/`; use this folder for design contracts and implementation decisions. Do not introduce a cloud service or authentication requirement for the initial local prototype unless the project scope changes explicitly.
