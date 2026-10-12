# MindMitra — Project Overview

## One-line description

MindMitra is a low-cost wearable-oriented assistant that uses physiological and movement signals to suggest a practical wellbeing activity, measures the response, and learns which activities appear helpful for each individual.

## Problem

Students may spend long periods studying, sitting, and using screens. Generic reminders often ignore a student's current physiological signals, available time, context, and past response to activities.

## Primary objective

Build a prototype that follows this loop:

**Sense → Understand → Recommend → Act → Measure → Learn → Personalize**

## Objectives

- Read PPG/heart-rate-related data, electrodermal activity (GSR/EDA), and movement data.
- Stream timestamped sensor data from an ESP32 to a laptop.
- Validate and clean data before interpreting it.
- Establish personal baselines rather than relying on universal thresholds.
- Estimate a cautious physiological-arousal state with signal-quality and motion checks.
- Recommend short activities such as breathing, stretching, yoga, meditation, hydration, standing, or a screen break when appropriate.
- Record pre-activity and post-activity measurements.
- Use repeated observations to estimate which activities tend to produce a useful response for that person.
- Provide logs and exports for evaluation.

## In-scope prototype

1. ESP32-S3 + MAX30102 + GSR/EDA module + motion sensor.
2. USB serial data transfer to a laptop during development.
3. Python data collection and processing.
4. Local storage and CSV export.
5. A lightweight dashboard for live values, quality status, activities, and history.
6. A rule-based recommendation engine before attempting machine learning.
7. A closed-loop activity evaluation record.

## Later or optional

- BLE transport instead of USB.
- Battery, charging/protection circuit, vibration motor, strap, and enclosure.
- More advanced ML or contextual-bandit experiments after sufficient validated data exists.

## Non-goals and limitations

- MindMitra is not a medical device and does not diagnose stress, anxiety, depression, or any other condition.
- Heart rate and GSR are affected by movement, temperature, excitement, exercise, caffeine, contact quality, and other factors.
- GSR is not a glucose sensor; do not claim blood-glucose measurement.
- A recommendation is a wellbeing suggestion, not a guaranteed treatment or proof of effectiveness.

## Success criteria

- Reliable sensor stream with timestamps and explicit data-quality indicators.
- Reproducible logging and export.
- Documented signal processing and baseline logic.
- Recommendations with explainable reasons and safe fallbacks when data quality is poor.
- Pre/post activity measurements saved consistently.
- Evaluation reports that distinguish observed response from causal proof.
