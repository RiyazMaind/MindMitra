# MindMitra — Project Overview

## One-line description

MindMitra is a wearable-assisted, personalized student wellbeing system: the student selects what they need help with, MindMitra recommends and guides a short activity, measures the pre/post physiological response, records subjective feedback separately, and improves future recommendations from accumulated individual history.

## Problem

Students may spend long periods studying, sitting, and using screens. Generic reminders ignore the student's own stated need, their available time, and their past response to specific activities.

## Student interaction

The student can:

- Select their current need — relaxation, improving focus, feeling restless, tiredness, or taking a break.
- Choose how much time they have available.
- Receive a suitable activity recommendation.
- Complete a guided activity such as breathing, meditation, stretching, yoga, or a short break.
- Provide feedback indicating whether the activity helped.
- View previous activities and their results.

Needs and activity categories are **configurable** (`app.config.NEEDS`, `app.config.ACTIVITIES`, `app.config.ACTIVITY_CATEGORIES`); the system is not hardcoded around a fixed list.

## Core workflow

**Student Input → Pre-Activity Measurement → Activity Recommendation → Guided Activity → Post-Activity Measurement → Response Analysis → Personalization → Improved Future Recommendations**

## Primary objective

Build a closed-loop prototype in which the student's selected need drives a recommendation, the physiological response and subjective feedback are recorded **separately**, and future rankings improve from reliable individual history.

## Objectives

- Read PPG/heart-rate-related data, electrodermal activity (GSR/EDA), and movement data.
- Stream timestamped sensor data from an ESP32 to a laptop over USB serial.
- Validate and clean data before interpreting it, and flag missing data, poor signal quality, and motion artifacts.
- Compare pre-activity and post-activity measurements over comparable time windows.
- Recommend short activities from a configurable catalogue using the selected need, available time, suitability, preferences, and history.
- Record pre/post measurements and the student's subjective feedback as separate outcomes.
- Update a per-student activity profile from reliable outcomes and improve future recommendations.
- Preserve raw data and provide logs/exports for evaluation.

## In-scope prototype (implemented unless noted)

1. ESP32-S3 + MAX30102 + GSR/EDA module + motion sensor; USB serial transfer to a laptop.
2. Python data collection, quality checks, and windowed feature extraction.
3. A configurable activity catalogue and Phase A rule-based recommendation engine.
4. Pre/post response analysis separating subjective feedback from physiological response.
5. Phase B lightweight personalization from accumulated history.
6. SQLite storage with additive migrations plus CSV export.
7. A lightweight local dashboard (Streamlit) for the closed-loop workflow.

## Later or optional

- BLE transport instead of USB.
- Battery, charging/protection circuit, vibration motor, strap, and enclosure.
- Per-student baseline collection and versioning.
- **Phase C**: a contextual-bandit or other suitable recommender evaluated only after sufficient real interaction data exists.
- Optional, separate WESAD-based signal-processing experiments. WESAD does **not** train the MindMitra personalization model; personalization must be based on relevant activity-response data collected by MindMitra itself.

## Non-goals and limitations

- MindMitra is **not** a medical device and does **not** diagnose stress, anxiety, depression, or any other condition.
- MindMitra does **not** detect whether a student is stressed and does **not** classify students into stress categories. The student explicitly selects the need.
- Heart rate and GSR are affected by movement, temperature, excitement, exercise, caffeine, contact quality, and other factors.
- A change in heart rate or skin conductance does **not** by itself mean the student feels better.
- GSR is not a glucose sensor; do not claim blood-glucose measurement.
- A recommendation is a wellbeing suggestion, not a guaranteed treatment or proof of effectiveness.

## Success criteria

- Reliable sensor stream with timestamps and explicit data-quality indicators.
- Reproducible session logging and export, preserving raw data.
- Documented signal processing, feature, and baseline logic.
- Recommendations with explainable reasons and safe fallbacks when data quality is poor.
- Pre/post measurements and subjective feedback saved consistently and separately.
- Personalized rankings that shrink toward a neutral prior and never overfit a single session.
- Evaluation reports that distinguish observed response from causal proof.
