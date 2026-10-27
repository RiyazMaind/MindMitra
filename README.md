# MindMitra

MindMitra is a wearable-assisted, personalized student wellbeing system built with an ESP32, physiological sensors, Python, and a personalized recommendation engine.

A student chooses **what they need help with**, receives a suitable short **activity**, completes a **guided activity**, tells the system **whether it helped**, and MindMitra uses accumulated individual history to improve **future recommendations**.

MindMitra is a **wellbeing-support prototype, not a medical device**. It does **not** detect, classify, or diagnose stress, anxiety, or any mental-health condition. The student explicitly selects their need; physiological signals are measured before and after an activity to *describe* the body's response, never to label a student.

## Core workflow

```
Student Input → Pre-Activity Measurement → Activity Recommendation
      → Guided Activity → Post-Activity Measurement → Response Analysis
      → Personalization → Improved Future Recommendations
```

| Step | Description |
|------|-------------|
| **Student Input** | The student selects a need (relaxation, focus, feeling restless, tiredness, break) and how much time they have. |
| **Pre-Activity Measurement** | A short physiological window is captured and its signal quality is checked. |
| **Activity Recommendation** | An activity is recommended from a configurable catalogue using need, time, suitability, preferences, and history. |
| **Guided Activity** | The student is guided through breathing, meditation, stretching, yoga, or a short break. |
| **Post-Activity Measurement** | A comparable post-activity window is captured under the same quality rules. |
| **Response Analysis** | Subjective feedback and physiological response are computed **and stored separately**. |
| **Personalization** | The student's activity profile is updated from reliable outcomes (Phase B). |
| **Improved Recommendations** | Future recommendations can rank activities using accumulated individual history (Phase C explores ML). |

## Recommendation and personalization phases

- **Phase A — Rule-based recommendation.** Transparent scoring from the student-selected need, available time, activity suitability, preferences/accessibility, and existing history. *Implemented.*
- **Phase B — Personalized scoring.** A per-student history of activity outcomes adjusts activity rankings using feedback, reliable physiological change, need/context, duration/completion, and the number/reliability of previous observations. Observations are shrunk toward a neutral prior so a single session cannot dominate. *Implemented (lightweight).*
- **Phase C — Machine learning.** After enough real interaction data, evaluate a contextual-bandit or other suitable recommender. **Not implemented.** MindMitra does not use stress classification as its model. WESAD may be used *separately* for signal-processing experiments, but it does not train the activity recommender.

## Repository layout

```
MindMitra/
├── app/
│   ├── main.py              # Application entry point
│   ├── config.py            # Centralized configuration (needs, activities, thresholds)
│   ├── sensors/             # Simulator + ESP32 serial ingestion
│   ├── processing/          # Signal quality checks + windowed feature extraction
│   ├── activities/          # Configurable activity catalogue
│   ├── recommendation/      # Phase A rule-based recommendation engine
│   ├── response/            # Pre/post response analysis (subjective vs physiological)
│   ├── personalization/     # Phase B per-student scoring profile
│   ├── database/            # SQLite schema, migrations, session logging
│   ├── baseline/            # Per-student baselines (planned)
│   ├── context/             # Non-sensor context (planned)
│   ├── state/               # Reserved; no stress classification (see docs/DECISIONS.md)
│   └── dashboard/           # Local Streamlit dashboard (closed-loop UI)
├── firmware/
│   └── esp32_s3_mindmitra/  # Reference ESP32-S3 firmware (Arduino IDE / PlatformIO)
├── docs/                    # Design and reference documentation (start at docs/README.md)
├── tests/                   # Unit and integration tests
├── requirements.txt
└── README.md
```

## Implemented features and quick starts

### Sensor simulator

Physical hardware (ESP32 + MAX30102 + GSR + MPU6050) is used for real capture, but the simulator generates synthetic physiological data so the pipeline can be developed and tested without hardware.

```bash
python -m app.sensors.simulator
```

```python
from app.sensors import SensorSimulator

sim = SensorSimulator(scenario="baseline", seed=42)
readings = sim.generate(duration_seconds=60)
sim.save_csv(readings, "baseline_60s.csv")
```

Scenarios (`baseline`, `normal`, `elevated`, `relaxation`, `motion_artifact`, `walking`) are **software test signals, not medically accurate physiology**. `walking` adds a step-like accelerometer gait so the dashboard's steps/stillness tracker can be exercised.

### ESP32 data ingestion

Reads the ESP32 combined CSV stream (11 fields — see `docs/DATA_CONTRACT.md`), validates each line, stamps a host-side UTC timestamp and session ID, and saves raw values locally.

```bash
# Live collection from an ESP32 (close the Arduino Serial Monitor first)
python -m app.sensors.ingest --source serial --port COM3 --duration 180

# Replay a recorded file (no hardware required)
python -m app.sensors.ingest --source file --file tests/fixtures/esp32_sample.csv
```

Output goes to `data/raw/<session_id>.csv` (accepted rows) and `data/raw/<session_id>.errors.csv` (rejected/skipped diagnostics).

### Sensor data quality and windowed features

The quality layer (`app/processing/quality.py`) annotates readings with modular checks (missing values, implausible ranges, GSR rails, stale data, motion quality) and never modifies raw data. The feature layer (`app/processing/features.py`) turns validated windows into compact, comparable numbers.

```bash
python -m app.processing.quality_cli  --input data/raw/<session_id>.csv
python -m app.processing.features_cli --input data/raw/<session_id>.csv --window-size 50
```

### Activity catalogue

```python
from app.activities import default_catalog

catalog = default_catalog()
catalog.for_need("relaxation", available_time_seconds=180)
```

Categories and activities are configured in `app.config` and are not hardcoded into the recommendation logic.

### Recommendation (Phase A)

```python
from app.recommendation import RecommendationEngine, RecommendationRequest

engine = RecommendationEngine()
result = engine.recommend(
    RecommendationRequest(student_id="student-1", need="relaxation",
                          available_time_seconds=180)
)
print(result.recommended.name, "-", result.reason)
```

### Response analysis and personalization (Phase B)

```python
from app.response import SubjectiveFeedback, analyze_response
from app.database import Database

analysis = analyze_response(
    activity_id="box_breathing", need="relaxation",
    pre_window=pre, post_window=post,
    feedback=SubjectiveFeedback(helped=True, rating=0.8),
    completed=True, duration_seconds=180,
)

with Database("data/mindmitra.db") as db:
    db.create_session("sess-1", student_id="student-1", need="relaxation")
    db.log_response(analysis, session_id="sess-1", student_id="student-1")
    profile = db.load_profile("student-1")
    print(profile.personalized_score("box_breathing", "relaxation"))
```

Each session records the anonymous student id, session id and timestamps, selected need, available time/context, recommended and performed activity, duration and completion, pre/post sensor features, signal-quality and motion indicators, subjective feedback, separate physiological-response features, and the recommendation method.

### Local dashboard (Streamlit)

The dashboard opens on a **Guided session** tab: the student says how they feel,
MindMitra suggests an activity, walks them through a timed on-screen guide
(breathing phases count down), and logs brief feedback. A second **Live sensor
readings** tab shows exactly what the device sends, row by row (a blank cell is
a missing/non-finite value, stored as null, never zero).

An **Activity** strip at the top of the page counts steps and measures how long
the student has been still, both derived from the live accelerometer magnitude.
After a configurable quiet period (30 minutes by default) it suggests standing
up and taking a short walk. These are approximate engineering defaults, not a
medical or sport tracker.

The sidebar picks the live data source: the built-in **simulator** (demo scenes
- mixed, sitting, or walking - so the page works and steps can be exercised
without hardware) or the real **serial** port. Only the source you select feeds
the readout; when serial is selected, no simulated values are mixed in.

```bash
pip install -r requirements.txt
streamlit run app/dashboard/app.py
# or
python -m app.dashboard
```

The port and baud rate come from `app.config.ESP32` (default port `COM6`,
`115200` baud); override them without touching the UI via the `MINDMITRA_PORT`
and `MINDMITRA_BAUD` environment variables. Readings are parsed exactly as sent
(see `docs/DATA_CONTRACT.md`). If the device disconnects, the view reports the
error and reconnects rather than inventing values.

The closed-loop orchestration (recommendation, response analysis, personalization,
history) still lives in the UI-free `app/dashboard/service.py` and the Python API
above; the SQLite database is unchanged.

`SerialCapture`'s parsing is unit-tested with injected fakes and the reference
firmware's output format is tested, but neither has been verified against a
physical ESP32-S3 end-to-end.

## Hardware

- **ESP32-S3** microcontroller (or compatible ESP32)
- **MAX30102** pulse oximeter / heart-rate (PPG) sensor
- **GSR/EDA** (electrodermal activity) sensor
- **MPU6050** accelerometer/gyroscope (module reports `WHO_AM_I = 0x70`, an MPU6500/MPU9250-family chip; identity and scales still being confirmed — see caveats)
- **Optional** vibration motor for activity guidance

Reference firmware that streams this contract is in `firmware/esp32_s3_mindmitra/` (Arduino IDE / PlatformIO). Build, flash, wiring, GPIO/ADC constraints, and the serial protocol are documented in `firmware/esp32_s3_mindmitra/README.md`. It defines an **ADC1-only** requirement for the GSR pin and a `#`-prefixed diagnostics channel that the parser skips.

**Bench verification (2026-10-26, one ESP32-S3):** the reference firmware was built with arduino-cli 1.5.1 (esp32 core 3.3.12), flashed to COM6 with a hash-verified upload, and consumed end-to-end by `SerialCapture`. A 180 s capture produced 4502 accepted rows with 0 rejected/wrong-field/malformed rows, one 576 ms device-time gap (~14 samples), and a header byte-for-byte identical to the contract. All three sensors initialised; motion reports `WHO_AM_I = 0x70`. Quality status: 47.2% of readings passed, with failures limited to `bpm_unavailable` (33.3% of rows) and `gsr_adc_rail_low` (29.1%). The raw capture and manifest are in `data/raw/`, and a real excerpt is checked in at `tests/fixtures/esp32_s3_mindmitra_real_20261026.csv`.

Still open from this bench run: the `bpm` heuristic has **not** been checked against a manual/reference pulse count, GSR baseline/contact was not stable (rail-low periods plus upward drift), and the exact motion chip/scales remain provisional. Only one board and one capture have been tested.

Transport is USB serial during development; BLE is a later phase behind the existing `ReadingSource` interface.

## Installation and testing

```bash
python -m venv .venv
# Windows:  .venv\Scripts\activate
# Linux/Mac: source .venv/bin/activate
pip install -r requirements.txt

python -m app.sensors.simulator   # demo the simulator
python -m app.main                # application entry point
pytest tests/ -v                  # run the test suite
```

There is no lint/type-check configuration in the repository; `pytest` is the verification command.

## Current status

- [x] Project structure and centralized configuration
- [x] Sensor simulator with 6 scenarios
- [x] ESP32 serial CSV ingestion (parse, validate, timestamp, save raw)
- [x] Sensor data quality & validation (ranges, missing, stale, motion)
- [x] Windowed feature extraction (HR, GSR, accel, gyro, quality)
- [x] Configurable activity catalogue
- [x] Phase A rule-based recommendation engine
- [x] Pre/post response analysis (subjective separate from physiological)
- [x] Phase B per-student personalization profile
- [x] SQLite schema, additive migrations, session logging
- [x] Local dashboard (Streamlit): live raw readout of the real ESP32-S3 serial stream
- [x] Pluggable capture (simulator available; real ESP32 serial is the dashboard default)
- [x] Reference ESP32-S3 firmware emitting the 11-field contract (verified on one physical board, 2026-10-26)
- [x] Closed-loop orchestration service (`app/dashboard/service.py`) with the recommendation, response, and personalization modules
- [x] Verify real ESP32-S3 serial capture end-to-end (flashed firmware, all sensors initialised, `SerialCapture` consumed a live 180 s capture)
- [ ] Sensor calibration: PPG vs reference pulse count; stable GSR contact/baseline; exact motion chip and scales
- [ ] Per-student baseline collection and versioning
- [ ] Phase C contextual-bandit / ML evaluation (after sufficient real data)
- [ ] BLE transport and wearable iteration

Physical hardware integration is **partially** validated: the reference firmware was flashed and a real ESP32-S3 capture was consumed end-to-end (see *Bench verification* above), with the sensor-calibration caveats listed there. Personalized learning at scale and real-world effectiveness have **not** been validated. The dashboard's session orchestration and both capture sources are unit-tested, and the firmware's real output is now covered by `tests/test_firmware_output.py`; however the Streamlit UI has not been run in this repository (Streamlit was not installable in the development environment), and only one board/capture has been exercised.

## Documentation

Start at [`docs/README.md`](docs/README.md). Key documents:

- [`docs/PROJECT_OVERVIEW.md`](docs/PROJECT_OVERVIEW.md) — goals, scope, non-goals
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — data flow and module boundaries
- [`docs/RECOMMENDATION_ENGINE.md`](docs/RECOMMENDATION_ENGINE.md) — recommendation and personalization design
- [`docs/DATA_MODEL.md`](docs/DATA_MODEL.md) — database schema and migrations
- [`docs/SAFETY_PRIVACY.md`](docs/SAFETY_PRIVACY.md) — safety, privacy, limitations

## License

This project is for educational/research purposes.
