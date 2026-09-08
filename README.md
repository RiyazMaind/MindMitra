# MindMitra v0.1

## What is MindMitra?

MindMitra is a software prototype for a wearable-oriented student wellbeing system. It monitors physiological signals to detect stress levels and provides personalized recommendations to help students manage their mental health.

## Purpose of v0.1

Version 0.1 establishes the project foundation with:
- Complete directory structure and module organization
- Centralized configuration system
- Basic application entry point
- Placeholder modules for all core functionality

**Current Status:** Project setup complete

## Current Sensor Source

For v0.1, sensor data comes from a **simulator** that generates synthetic physiological signals. The simulator will be replaced by real hardware in future versions.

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
│   ├── raw/                 # Raw sensor data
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

# Run the application
python -m app.main
```

## Usage

```bash
# Start MindMitra
python -m app.main
```

## Current Status

- [x] Project structure created
- [x] Configuration system implemented
- [x] Application entry point established
- [ ] Sensor simulator (v0.2)
- [ ] Signal processing (v0.3)
- [ ] Database schema (v0.4)
- [ ] Recommendation engine (v0.5)
- [ ] Dashboard (v0.6)

## License

This project is for educational/research purposes.
