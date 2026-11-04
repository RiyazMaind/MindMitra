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

## D-016 — Capture is pluggable; the simulator stays the default
**Status:** Accepted.

Capture is abstracted behind a single `CaptureSource` strategy (`app/sensors/capture.py`) that returns one window of `RawReading` objects plus diagnostics. `SimulatorCapture` wraps `app.sensors.simulated` (software test signals, the default); `SerialCapture` reads real ESP32-S3 readings over USB serial through the existing `SerialSource`/`parse_line`, applying no simulation conversion and inventing no values. The dashboard service takes an optional `source` and otherwise defaults to the simulator, so existing simulator behaviour is unchanged. Capture reports an explicit status (`ok`/`empty`/`closed`/`error`); a transport error still returns the partial window, and the service raises `CaptureError` only when zero usable readings are available. Malformed, non-finite, or missing readings are handled by the parser/quality layers (null + flag), never substituted with zeros. The COM port and baud rate are chosen in the UI; the port is opened lazily and closed after every capture. Real hardware readings are **not yet verified end-to-end**; the parsing path is covered by injected fakes only.

## D-017 — Firmware streams the contract; diagnostics are `#`-prefixed and never fake data
**Status:** Accepted.

The reference ESP32-S3 firmware (`firmware/esp32_s3_mindmitra/`) is written ABOVE the existing contract rather than changing it: it emits the exact 11 fields in order at 115200 baud / ~25 Hz, and its header string is checked against `app/sensors/contract.py::HEADER_ROW` by `tests/test_firmware_output.py` to prevent field-order drift. All non-data output is `#`-prefixed so the parser treats it as `SKIPPED`; the firmware never prints bare text that could be parsed as a row. To honour the "no zeros for missing data" rule, a failed motion sensor is emitted as `nan` (stored as null with a `non_finite:*` quality flag), and because the integer fields `ir`/`gsr_adc` cannot be null in this contract version, no data rows are emitted while the MAX30102 is unavailable (the firmware retries and resumes). The BPM value is an explicit, unvalidated heuristic and returns `0` when no plausible beat is found; motion units remain provisional (`WHO_AM_I = 0x70`). The firmware output format is software-tested; flashing and physical sensor verification remain outstanding and must not be described as done until the device is exercised end-to-end through `SerialCapture`.

## D-018 — The bench serial format is the contract; the parser tolerates its superficial variants
**Status:** Accepted.

The format the original collector read (11 fields at 115200 baud) is the same
field set and order as `app/sensors/contract.py`; the only observed difference
is optional spaces after the commas. Rather than fork a second format, the
contract is preserved and `parse_line` was made tolerant at the edges: a header
printed with spaces is recognised as a header (compared against `FIELDS` after
stripping), whitespace around data fields is stripped, and empty *float* fields
are stored as null with a `missing:<field>` flag. Empty *integer* fields remain
malformed because the contract has no null for `time_ms`/`ir`/`gsr_adc`. The
original collector parsed every field with `float()` and wrote all-float
columns, so integer fields also accept integral decimals (`40.0` → `40`) to keep
old captures replayable; non-integral values remain malformed. The
default serial port is a configurable value (`app.config.ESP32["port"]`, `COM6`)
that the dashboard preselects but does not force, and the baud rate stays
configurable. This keeps the contract stable and avoids inventing zeros.

## D-019 — The dashboard is a live raw device readout
**Status:** Accepted.

The runnable Streamlit dashboard (`app/dashboard/app.py`) was reduced to a single
purpose: show the raw ESP32-S3 stream exactly as received, with no on-screen
inputs, questions, buttons, simulation, or analysis. It opens the configured port
(`app.config.ESP32["port"]`, default `COM6`) at the configured baud rate and
continuously displays a table of recent rows in contract order, with
missing/non-finite values as blanks rather than zeros; port/baud can be
overridden via the `MINDMITRA_PORT`/`MINDMITRA_BAUD` environment variables. The
port is opened lazily and a read failure is reported and retried (no crash, no
invented values). The UI-free closed-loop orchestration (`app/dashboard/service.py`)
and the pluggable capture abstraction are unchanged and remain available through
the Python API; the SQLite database and existing data are untouched. This
supersedes the UI default described in D-016 (the capture abstraction itself is
unchanged).

## D-020 — Consented pilot: local data, 12-month retention, two ways to leave
**Status:** Accepted (2026-11-02). Protocol: [PILOT_PROTOCOL.md](PILOT_PROTOCOL.md).

The first real closed-loop collection uses the existing schema. Consent is `granted` or `withdrawn` on `students.consent_status`; NULL is a demo or development id and is excluded from pilot coverage. A pilot session requires `granted` on a pseudonymous id and a device capture; the simulator is refused before a window is read. Withdrawal deletes that id's sessions and raw files inside the raw-data directory and keeps the row as `withdrawn`. Full erasure also deletes the row. Data stays on the prototype machine. After withdrawal it is deleted immediately; otherwise it is erased 12 months after that id's last session. The target cohort is about 10 students with about 30 sessions each. Effectiveness metrics are not part of this decision; they are written in Step 5 before any retraining.

## Open implementation choices

- Final API/CLI boundaries for a session orchestration loop.
- Exact pre/post window lengths after initial data collection.
- Per-student baseline update policy and minimum acceptable data quality.
- The exact Phase C model choice and its offline evaluation protocol.
- BLE and wearable power architecture after the laptop-first pipeline is stable.
- Field trial of `SerialCapture` against a physical ESP32-S3 (port/baud, dropped-line handling, firmware version reporting).
