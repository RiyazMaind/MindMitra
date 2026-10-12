# MindMitra Documentation

This folder is the project documentation source of truth for MindMitra: a low-cost wearable-oriented student wellbeing prototype that senses physiological and motion signals, recommends a suitable short activity, measures the response, and gradually personalizes future recommendations.

## Read in this order

1. [Project Overview](PROJECT_OVERVIEW.md) — goals, scope, and what the project does not claim.
2. [Architecture](ARCHITECTURE.md) — hardware-to-software data flow and software boundaries.
3. [Implementation Roadmap](ROADMAP.md) — phased plan from reliable serial data to closed-loop personalization.
4. [Data Contract](DATA_CONTRACT.md) — current ESP32 CSV format and proposed normalized records.
5. [Sensor Processing](SENSOR_PROCESSING.md) — signal-quality checks, baseline, features, and motion artifacts.
6. [Data Quality](DATA_QUALITY.md) — implemented validation/quality checks and thresholds.
7. [Data Model](DATA_MODEL.md) — proposed SQLite tables.
8. [Recommendation Engine](RECOMMENDATION_ENGINE.md) — rules-first approach and response learning.
9. [Testing and Evaluation](TESTING.md) — unit, integration, hardware, and controlled evaluation.
10. [Safety, Privacy, and Ethics](SAFETY_PRIVACY.md) — limitations and data minimization.
11. [Development Setup](DEVELOPMENT_SETUP.md) — Python/backend/frontend workflow.
12. [Architecture Decisions](DECISIONS.md) — decisions and assumptions to keep explicit.

## Current prototype status

- ESP32-S3 streams combined CSV data over USB serial.
- MAX30102 responds at I²C address `0x57`; IR samples and an estimated BPM are being printed.
- The motion module responds at I²C address `0x68`. Its `WHO_AM_I` register returns `0x70`, not the standard MPU6050 value, so the exact chip and conversion scales remain unconfirmed. A direct-register test is currently producing stable-looking data using provisional MPU6050-compatible register assumptions.
- GSR analog readings are available on GPIO 4; stability and electrical range still need validation.
- Python serial collection and data-quality/validation checks are implemented and tested; processing, dashboard, recommendations, and closed-loop learning remain software milestones, not assumed completed features.

## Documentation rules

- Distinguish implemented, tested, planned, and experimental features.
- Do not infer psychological stress or a clinical condition directly from heart rate or GSR.
- Use individual baselines, signal-quality checks, and motion-artifact checks.
- Preserve raw data separately from processed features and recommendations.
- Keep sensor units, sampling assumptions, and firmware/software versions recorded with experiments.
