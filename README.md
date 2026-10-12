# MindMitra v0.1

## What is MindMitra?

MindMitra is a software prototype for a wearable-oriented student wellbeing system. It monitors physiological signals to detect stress levels and provides personalized recommendations to help students manage their mental health.

## Purpose of v0.1

Version 0.1 establishes the project foundation with:
- Complete directory structure and module organization
- Centralized configuration system
- Basic application entry point
- **Sensor Simulator** for generating test physiological data
- Placeholder modules for remaining core functionality

**Current Status:** Sensor Simulator implemented

## Sensor Simulator

### Why it exists

Physical hardware (ESP32 + MAX30102 + GSR + MPU6050) is not yet available. The sensor simulator generates realistic synthetic physiological data so the downstream software pipeline (signal processing, state detection, recommendations) can be developed and tested against controlled inputs.

When the ESP32 hardware arrives, this module will be swapped out for a live sensor source. **No downstream modules need to change** — they consume the same `SensorReading` data structure regardless of the data source.

### Current sensor fields

| Field | Unit | Source (future hardware) |
|-------|------|--------------------------|
| `timestamp` | ISO 8601 datetime | System clock on ESP32 |
| `heart_rate` | BPM | MAX30102 PPG sensor |
| `gsr` | µS (microsiemens) | GSR/EDA sensor |
| `motion` | g-force magnitude | MPU6050 accelerometer |

### Test scenarios

The simulator supports five scenarios, each producing controlled test data for a specific pipeline-testing purpose. **These are software test signals, not medically accurate physiology.**

| Scenario | Purpose | Key characteristics |
|----------|---------|---------------------|
| **baseline** | Establish individual baseline | Stable HR/GSR, low motion, small natural variation |
| **normal** | Typical daily readings | Moderate natural variation, low-moderate movement |
| **elevated** | Sustained physiological change | Higher HR and GSR vs baseline, low motion |
| **relaxation** | Post-activity recovery | Gradual decrease from elevated toward resting |
| **motion_artifact** | Signal quality testing | High movement, unstable HR/GSR, sudden spikes |

### Quick start

```bash
# Run the CLI demo (30 seconds of data for 3 scenarios)
python -m app.sensors.simulator

# Generate readings programmatically
from app.sensors import SensorSimulator

sim = SensorSimulator(scenario="baseline", seed=42)
readings = sim.generate(duration_seconds=60)
sim.save_csv(readings, "baseline_60s.csv")
```

### Reproducibility

Pass the same `seed` to get identical output every time:

```python
a = SensorSimulator(scenario="baseline", seed=42)
b = SensorSimulator(scenario="baseline", seed=42)
assert a.generate() == b.generate()
```

## ESP32 Data Ingestion

The ingestion pipeline reads the ESP32 combined CSV stream (11 fields — see
`docs/DATA_CONTRACT.md`), validates each line, stamps it with a host-side UTC
receive timestamp and session ID, and saves raw values locally. Malformed and
skipped lines are counted and logged separately.

```bash
# Live collection from an ESP32 (close the Arduino Serial Monitor first)
python -m app.sensors.ingest --source serial --port COM3 --duration 180

# Replay a recorded file (no hardware required)
python -m app.sensors.ingest --source file --file tests/fixtures/esp32_sample.csv
```

Output goes to `data/raw/<session_id>.csv` (accepted rows, raw values) and
`data/raw/<session_id>.errors.csv` (rejected/skipped diagnostics).

## Sensor Data Quality

The quality layer (`app/processing/quality.py`) annotates readings with
modular checks for missing/non-finite values, implausible ranges, GSR rails,
stale data, and motion-sensor quality. It never modifies raw data.

```bash
# Assess a raw session CSV; writes <input>.quality.csv (raw file untouched)
python -m app.processing.quality_cli --input data/raw/<session_id>.csv
```

See `docs/DATA_QUALITY.md` for the checks, thresholds, and limitations.

## Future Hardware

- **ESP32** microcontroller
- **MAX30102** pulse oximeter/heart rate sensor
- **GSR/EDA** (Galvanic Skin Response/Electrodermal Activity) sensor
- **MPU6050** accelerometer/gyroscope for motion tracking

## Core Loop

MindMitra follows a continuous improvement cycle:

```
Sense → Understand → Recommend → Act → Measure → Learn → Personalize
```

| Step | Description |
|------|-------------|
| **Sense** | Collect physiological data from sensors |
| **Understand** | Process signals and detect stress patterns |
| **Recommend** | Suggest appropriate wellbeing activities |
| **Act** | Deliver recommendations to the user |
| **Measure** | Track response to interventions |
| **Learn** | Analyze outcomes and improve models |
| **Personalize** | Adapt to individual user patterns |

## Project Structure

```
MindMitra/
├── app/
│   ├── __init__.py
│   ├── main.py              # Application entry point
│   ├── config.py            # Centralized configuration
│   ├── sensors/             # Sensor data collection
│   │   ├── __init__.py
│   │   ├── models.py        # SensorReading dataclass
│   │   └── simulator.py     # SensorSimulator + CLI demo
│   ├── processing/          # Signal processing & feature extraction
│   ├── baseline/            # Baseline calibration
│   ├── state/               # Real-time state detection
│   ├── context/             # Contextual awareness
│   ├── recommendation/      # Recommendation engine
│   ├── activities/          # Activity management
│   ├── response/            # Response tracking
│   ├── personalization/     # Personalization engine
│   ├── database/            # SQLite data storage
│   └── dashboard/           # Visualization (future)
├── data/
│   ├── raw/                 # Raw sensor data (CSV exports)
│   ├── processed/           # Processed features
│   └── exports/             # Exported reports
├── tests/                   # Unit tests
├── requirements.txt         # Python dependencies
└── README.md                # This file
```

## Module Descriptions

| Module | Purpose |
|--------|---------|
| `sensors` | Collect data from simulator or ESP32 hardware |
| `processing` | Filter noise, extract features from raw signals |
| `baseline` | Establish and update individual baseline measurements |
| `state` | Detect current stress/emotional state |
| `context` | Consider environmental and temporal context |
| `recommendation` | Generate personalized activity suggestions |
| `activities` | Manage available wellbeing activities |
| `response` | Track user response to recommendations |
| `personalization` | Learn and adapt to individual patterns |
| `database` | Store all data in SQLite database |
| `dashboard` | Visualize data and system status (future) |

## Installation

```bash
# Create virtual environment
python -m venv .venv

# Activate environment
# Windows:
.venv\Scripts\activate
# Linux/Mac:
source .venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Run the sensor simulator demo
python -m app.sensors.simulator

# Run tests
pytest tests/ -v
```

## Usage

```bash
# Run the sensor simulator demo
python -m app.sensors.simulator

# Start MindMitra
python -m app.main
```

## Current Status

- [x] Project structure created
- [x] Configuration system implemented
- [x] Application entry point established
- [x] Sensor simulator with 5 scenarios
- [x] ESP32 serial CSV ingestion (parse, validate, timestamp, save raw)
- [x] Sensor data quality & validation (ranges, missing, stale, motion)
- [ ] Signal processing features (v0.3)
- [ ] Database schema (v0.4)
- [ ] Recommendation engine (v0.5)
- [ ] Dashboard (v0.6)

## License

This project is for educational/research purposes.
