# System Architecture

## High-level flow

```text
MAX30102 (PPG) ─┐
GSR / EDA ──────┼─> ESP32-S3 ──USB serial──> Python ingestion (app/sensors)
Motion sensor ─┘                                   │
                                                   v
                                        Validation + quality checks
                                        (app/processing/quality.py)
                                                   │
                                                   v
                                        Windowed feature extraction
                                        (app/processing/features.py)
                                                   │
        student-selected need ──────────┐          │
        available time / context ───────┼──────────┤
                                        v          v
                              Rule-based recommendation (app/recommendation)
                                        │
                                        v
                              Guided activity (guidance + timer)
                                        │
                                        v
                    Post-activity measurement (same quality rules)
                                        │
                                        v
                    Response analysis (app/response)
                    subjective feedback  +  physiological features
                                        │
                                        v
                    Personalization (app/personalization) + storage
                                        │
                                        └──> Improved future recommendations
```

The loop is **student-driven**: the student selects the need, and physiology is measured before and after an activity to describe a response. MindMitra never infers or classifies a stress state.

## Layers and responsibilities

### 1. Embedded firmware
- Read sensors and emit timestamped readings.
- Keep the serial data format stable and documented (`docs/DATA_CONTRACT.md`).
- Report initialization failures and sensor availability explicitly.
- Avoid claiming a sensor is validated merely because it responds over I²C.
- Implemented in `firmware/esp32_s3_mindmitra/` (Arduino IDE / PlatformIO). It streams the 11-field contract at 115200 baud, ~25 Hz, prefixes all diagnostics with `#` (skipped by the parser), and never emits fabricated values: motion failures are sent as `nan`, and data rows are withheld while the required MAX30102 is unavailable. Build/wiring/protocol details are in `firmware/esp32_s3_mindmitra/README.md`.

### 2. Ingestion — `app/sensors/`
- Read USB serial through PySerial during the first software phase (`sources.py`).
- Parse only valid rows, preserve original timestamps, and record malformed/dropped rows (`parser.py`, `collector.py`).
- Store raw values before processing (`storage.py`).
- Transport is isolated behind `ReadingSource` so USB can be replaced by BLE later.

### 3. Signal processing — `app/processing/`
- Validate ranges and missing values, and calculate signal-quality and motion flags (`quality.py`).
- Derive windowed heart-rate, GSR/EDA change, accelerometer, and gyroscope features and a per-window quality summary (`features.py`).
- Detect likely movement artifacts before using pulse-related features.
- Track units and the feature version used to produce each feature.

### 4. Student input and context
- The student-selected need, available time, preferences/accessibility, and non-sensor context are the primary inputs to a recommendation.
- Context is supplied by the student or app, not inferred from sensors. See `app/context/` (planned) and `app.recommendation.RecommendationRequest`.

### 5. Activity catalogue — `app/activities/`
- Describes available activities, their categories, the needs they suit, and their duration ranges.
- Driven by `app.config.ACTIVITIES`; extend the catalogue without changing recommendation code.

### 6. Recommendation engine — `app/recommendation/`
- **Phase A**: transparent rules combining the selected need, time fit, suitability, preferences, and (when available) history.
- Returns a recommendation plus a human-readable reason and an engine version.
- If no activity matches the need/time, offers a neutral break rather than inventing a physiological reason.
- Consumes an optional personalization profile for the history term.

### 7. Response analysis — `app/response/`
- Compares a valid pre-activity window with a comparable post-activity window.
- Produces **signed physiological change features** (HR, GSR, accelerometer) and, only when both windows pass quality checks, a heuristic, explicitly non-causal response score.
- Keeps **subjective feedback** distinct from physiological features.

### 8. Personalization — `app/personalization/`
- Maintains a per-student history of activity outcomes (subjective and reliable physiological, by need).
- Shrinks observed means toward a neutral prior so a single session cannot dominate; requires a minimum number of observations.
- Persisted and reloaded through `app/database`.

### 9. Storage and UI — `app/database/`, `app/dashboard/`
- SQLite stores students, sessions, recommendation/response records, and feature windows; raw readings stay in CSV and are linked by path (`docs/DATA_MODEL.md`).
- Migrations are additive and versioned (`PRAGMA user_version`); existing data is never dropped or reset.
- The dashboard's Streamlit entry point (`app/dashboard/app.py`) is a live readout of the raw device stream: it opens the configured ESP32 port and continuously shows rows exactly as received, with no on-screen inputs or analysis. The closed-loop orchestration (`app/dashboard/service.py`) is UI-free and still reuses the modules above through the Python API.
- Reading capture is pluggable (`app/sensors/capture.py`): a `CaptureSource` returns one window of contract `RawReading`s with diagnostics. The simulator is the default; `SerialCapture` reads a real ESP32-S3 over USB serial through the same parser. The service takes an optional `source`; the live view reads `SerialSource` directly.

## Repository boundary

The implementation lives under `app/` (Python), with design contracts and decisions under `docs/`. There is no separate `backend/` or `frontend/` tree and no frontend framework for the initial laptop prototype. Do not introduce a cloud service or authentication requirement for the initial local prototype unless the project scope changes explicitly.

## Retained-but-unused packages

`app/state/` is retained only so earlier imports do not break. It contains no classifier and no physiological-state engine; MindMitra has no stress-state estimation. Residual logic there, if ever added, must stay non-diagnostic signal-quality screening. See `docs/DECISIONS.md` (D-005) and `docs/SAFETY_PRIVACY.md`.

## Current implementation status

Implemented and tested: ingestion (`app/sensors`), quality checks and windowed features (`app/processing`), the activity catalogue (`app/activities`), Phase A recommendation (`app/recommendation`), response analysis (`app/response`), Phase B personalization (`app/personalization`), SQLite schema/migrations/session logging (`app/database`), and the local dashboard (`app/dashboard`). Capture is pluggable between the simulator (default) and real ESP32-S3 USB serial (`app/sensors/capture.py`). The dashboard's session orchestration and both capture sources are unit-tested; the Streamlit UI has **not** been run in this repository because Streamlit was not installable in the development environment. `SerialCapture` parsing is covered with injected fakes but has **not** been verified against physical hardware end-to-end; per-student baselines, BLE, and Phase C ML remain planned.
