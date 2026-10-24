"""
MindMitra v0.1 - Configuration
================================
Centralized configuration for the MindMitra project.
"""

from enum import Enum

# Project metadata
PROJECT_NAME = "MindMitra"
VERSION = "0.1"


# ── Sensor configuration ────────────────────────────────────────────
SENSOR_SOURCE = "simulator"  # Options: "simulator", "esp32"


# ── Simulation configuration ────────────────────────────────────────
SIMULATION = {
    "enabled": True,
    "duration_seconds": 300,  # 5 minutes
    "sampling_rate_hz": 50,
    "noise_level": 0.1,
}

# Demo duration (short run for CLI demos)
DEMO_DURATION_SECONDS = 30  # 30 seconds for quick demos
DEMO_PRINT_LIMIT = 15  # Max rows to print in CLI demo


# ── Simulator scenario parameters ───────────────────────────────────
# These define the physiological ranges and noise characteristics for
# each test scenario.  They are SOFTWARE TEST values, NOT medically
# accurate representations of human physiology.
#
# Each scenario dict contains:
#   hr_mean       – target heart-rate mean (BPM)
#   hr_noise_std  – heart-rate noise standard deviation
#   gsr_mean      – target GSR mean (µS)
#   gsr_noise_std – GSR noise standard deviation
#   motion_mean   – target motion mean (g)
#   motion_noise_std – motion noise standard deviation

SCENARIO_CONFIG = {
    "baseline": {
        "hr_mean": 72.0,
        "hr_noise_std": 1.5,
        "gsr_mean": 5.0,
        "gsr_noise_std": 0.3,
        "motion_mean": 0.05,
        "motion_noise_std": 0.02,
    },
    "normal": {
        "hr_mean": 75.0,
        "hr_noise_std": 2.5,
        "gsr_mean": 5.5,
        "gsr_noise_std": 0.5,
        "motion_mean": 0.10,
        "motion_noise_std": 0.05,
    },
    "elevated": {
        "hr_mean": 95.0,
        "hr_noise_std": 3.0,
        "gsr_mean": 8.5,
        "gsr_noise_std": 0.8,
        "motion_mean": 0.08,
        "motion_noise_std": 0.03,
    },
    "relaxation": {
        "hr_mean": 68.0,
        "hr_noise_std": 2.0,
        "gsr_mean": 4.0,
        "gsr_noise_std": 0.4,
        "motion_mean": 0.04,
        "motion_noise_std": 0.02,
    },
    "motion_artifact": {
        "hr_mean": 80.0,
        "hr_noise_std": 8.0,
        "gsr_mean": 6.0,
        "gsr_noise_std": 2.0,
        "motion_mean": 0.80,
        "motion_noise_std": 0.40,
    },
    "walking": {
        "hr_mean": 92.0,
        "hr_noise_std": 2.5,
        "gsr_mean": 6.0,
        "gsr_noise_std": 0.5,
        "motion_mean": 1.0,
        "motion_noise_std": 0.25,
    },
    # Sitting at a desk with brief hand/wrist bursts (typing, occasional
    # gesture) between quiet periods - the scene the study-session timer
    # must NOT mistake for sustained activity.
    "typing": {
        "hr_mean": 72.0,
        "hr_noise_std": 1.5,
        "gsr_mean": 5.0,
        "gsr_noise_std": 0.3,
        "motion_mean": 0.05,
        "motion_noise_std": 0.02,
    },
}

# List of valid scenario names (convenience)
VALID_SCENARIOS = list(SCENARIO_CONFIG.keys())


# ── Raw data output ─────────────────────────────────────────────────
RAW_DATA_DIR = "data/raw"


# ── Ingestion configuration ─────────────────────────────────────────
# Host-side collection defaults for the ESP32 CSV stream.  See
# docs/DATA_CONTRACT.md and app/sensors/ingest.py.
INGESTION = {
    "output_dir": RAW_DATA_DIR,
    "max_valid": None,        # stop after N accepted rows (None = unlimited)
    "duration_seconds": None,  # stop after N seconds (None = unlimited)
    "firmware_version": None,  # record with each session when known
    "device": "ESP32-S3",
}



# ── Database configuration ──────────────────────────────────────────
DATABASE_PATH = "data/mindmitra.db"


# ── ESP32 serial defaults ───────────────────────────────────────────
# `port` is only a default used by the ingest CLI and the dashboard's
# manual-entry fallback; the dashboard still lists and lets you pick any
# detected port at runtime.  COM6 is the bench port known to work with the
# reference firmware; change it for your machine.
ESP32 = {
    "port": "COM6",
    "baud_rate": 115200,
    "timeout": 1,
}


# ── Signal processing defaults (placeholder) ────────────────────────
SIGNAL_PROCESSING = {
    "window_size": 10,
    "filter_cutoff": 5.0,
    "artifact_threshold": 0.5,
}


# ── Sensor data quality & validation (Phase 2) ──────────────────────
# Thresholds for the modular quality checks in app/processing/quality.py.
# These are plausibility/range limits for validation, not physiology.
# Motion values are provisional until the chip/scales are confirmed
# (docs/DATA_CONTRACT.md caveats).
QUALITY = {
    # MAX30102 BPM estimate (0 = "no valid beat", handled by beat_validity)
    "bpm_min": 20.0,
    "bpm_max": 220.0,
    # MAX30102 IR: 18-bit raw sample
    "ir_min": 0,
    "ir_max": 262143,
    # GSR ADC: 12-bit nominal range, rail margin used to flag saturation
    "gsr_adc_min": 0,
    "gsr_adc_max": 4095,
    "gsr_rail_margin": 32,
    # Motion (provisional scaling, units NOT confirmed yet)
    "accel_axis_max": 39.2,     # m/s^2 (4 g) per axis
    "gyro_axis_max": 8.0,       # rad/s per axis
    "accel_magnitude_max": 49.05,  # m/s^2 (5 g) vector magnitude
    "accel_magnitude_tolerance": 0.5,  # |magnitude - sqrt(ax^2+...)|
    # Stationary gravity sanity (expected ~9.81 m/s^2)
    "gravity_reference": 9.81,
    "gravity_min": 9.0,
    "gravity_max": 10.5,
    "gravity_deviation_tolerance": 0.5,
    # Stale data: device time_ms gap considered a dropped/stuck stream
    "stale_gap_ms": 1000,
    # Motion windows
    "motion_window_size": 50,
    "movement_std_threshold": 0.5,   # std of accel magnitude: above = moving
    "gyro_still_bias_max": 0.3,      # mean gyro magnitude while still (rad/s)
    "min_motion_samples": 5,
}


# ── Windowed feature extraction (Phase 3) ───────────────────────────
# Thresholds for app/processing/features.py.  Window sizes are sample
# counts and are configurable per call.  Motion-derived values inherit
# the provisional scaling caveat from the quality layer.
FEATURES = {
    "window_size": 50,             # default samples per feature window
    "min_samples": 3,              # min usable samples to compute a feature
    "min_hr_valid_fraction": 0.5,  # below -> heart-rate features unreliable
    "max_rail_fraction": 0.2,      # above -> GSR features unreliable
    "movement_std_threshold": 0.5,  # accel magnitude std above = moving
    "version": "features-v1",
}


# ── Activity tracking (steps, dashboard) ────────────────────────────
# A lightweight, approximate live *step* counter driven by the
# accelerometer magnitude (app/dashboard/activity_tracker.py).
# Thresholds are engineering defaults, not validated biomechanics:
#
#     - deviation   = |accel_magnitude - gravity_reference| (m/s^2)
#     - a "step"    counted on a rising edge crossing step_threshold,
#                    clamped by step_min_interval_seconds (cadence cap)
#
# Minor/short movements (e.g. small hand gestures while sitting) are
# ignored: motion must persist for movement_min_duration_seconds (brief
# dips up to movement_gap_seconds don't break it) before a rising edge
# can produce a step.  Set movement_min_duration_seconds to 0 to
# disable the debounce.
#
# Sitting/study-session timing and the movement states that drive it
# live in MOVEMENT below (app/processing/movement.py), not here.
#
# Any threshold can be overridden without touching code.
ACTIVITY_TRACKING = {
    "gravity_reference": 9.81,
    "movement_threshold": 0.4,       # m/s^2 deviation = moving (step gate)
    "step_threshold": 1.1,           # m/s^2 deviation = a step's rising peak
    "step_min_interval_seconds": 0.28,  # cadence cap (~214 steps/min max)
    "movement_min_duration_seconds": 1.5,  # motion must last this long to count
    "movement_gap_seconds": 0.5,     # dips this short don't break the motion streak
}


# ── Movement classification + study-session timer ───────────────────
# Thresholds and timings for app/processing/movement.py (rolling-window
# movement states) and the study-session break reminder that consumes
# them (app/dashboard/study_session.py).
#
# These are PROVISIONAL engineering defaults, not validated
# biomechanics: every threshold must be calibrated against recorded
# sensor data from the actual device and wrist placement before the
# classification is trusted (docs/MOVEMENT_SESSION.md documents the
# calibration procedure).  Units: seconds unless noted, m/s^2 for
# dynamic-acceleration thresholds, rad/s for gyro.
MOVEMENT = {
    # ── signal conditioning ──
    "gravity_reference": 9.81,       # m/s^2 fallback when no accel yet
    "gravity_time_constant": 2.0,    # s, EMA time constant for gravity estimate
    # ── rolling windows ──
    "window_seconds": 30.0,          # feature window length (initial: 30 s)
    "evaluation_step_seconds": 30.0, # cadence of window evaluation; equals
                                     # window => disjoint windows (clean
                                     # consecutive-window confirmation)
    "expected_rate_hz": 25.0,        # firmware SAMPLE_RATE_HZ (coverage math)
    "min_samples": 10,               # min samples in a window to judge it
    "min_coverage": 0.5,             # min valid-sample coverage of a window
    # ── window classification thresholds (CALIBRATE) ──
    "sample_active_threshold": 0.6,      # m/s^2 dynamic magnitude = active sample
    "intensity_threshold": 0.8,          # m/s^2 mean dynamic magnitude per window
    "active_fraction_min": 0.30,         # min share of active samples per window
    "gyro_active_threshold": 0.5,        # rad/s gyro magnitude = active sample
    "gyro_fraction_min": 0.30,           # min share of active gyro samples
    # ── confirmation & hysteresis ──
    "confirm_windows": 2,            # consecutive ACTIVE -> SUSTAINED_ACTIVITY
    "release_windows": 2,            # consecutive LOW -> leave current state
    # ── data status ──
    "stale_after_seconds": 5.0,      # no samples for this long => STALE;
                                     # a gap this long also invalidates the
                                     # in-progress window evidence
    # ── study-session break reminder ──
    "break_reminder_seconds": 2700.0,  # 45 minutes of continuous session
}


# ── Student needs (configurable) ────────────────────────────────────
# The student explicitly selects what they need help with.  MindMitra
# does NOT infer a need or a stress level from physiology.  Add or
# rename needs here rather than hardcoding them across the system.
NEEDS = {
    "relaxation": {"label": "Relaxation"},
    "focus": {"label": "Improve focus"},
    "restless": {"label": "Feeling restless"},
    "tiredness": {"label": "Tiredness"},
    "break": {"label": "Take a break"},
}
DEFAULT_NEED = "relaxation"


# ── Student feelings (self-reported) ────────────────────────────────
# A friendlier front door to the needs above: the student picks how they
# feel right now, and that maps to one of the existing needs.  These are
# self-reported labels chosen by the student; MindMitra never infers a
# feeling or a stress level from physiology (docs/SAFETY_PRIVACY.md).
FEELINGS = {
    "calm": {"label": "Calm or okay", "need": "relaxation"},
    "stressed": {"label": "Stressed or tense", "need": "relaxation"},
    "restless": {"label": "Restless or fidgety", "need": "restless"},
    "unfocused": {"label": "Unfocused or scattered", "need": "focus"},
    "tired": {"label": "Tired or low energy", "need": "tiredness"},
    "overwhelmed": {"label": "Overwhelmed, need a break", "need": "break"},
}
DEFAULT_FEELING = "stressed"


# ── Activity categories (configurable) ──────────────────────────────
# Categories are labels for grouping activities; the catalogue itself is
# defined in ACTIVITIES below and can be extended without code changes.
ACTIVITY_CATEGORIES = (
    "breathing",
    "meditation",
    "stretching",
    "yoga",
    "movement",
    "break",
    "hydration",
)


# ── Activity catalogue (configurable) ───────────────────────────────
# Each activity declares which student needs it suits, a duration range,
# guidance text, and optional accessibility/safety notes.  Times are in
# seconds.  This is the single source of truth for the activity catalogue
# (see app/activities/catalog.py).
ACTIVITIES = [
    {
        "id": "box_breathing",
        "name": "Box breathing",
        "category": "breathing",
        "needs": ["relaxation", "restless", "focus", "break"],
        "default_duration_seconds": 180,
        "min_duration_seconds": 60,
        "max_duration_seconds": 600,
        "instructions": "Breathe in 4s, hold 4s, out 4s, hold 4s. Repeat.",
        "safety_notes": "Stop if you feel light-headed and breathe normally.",
        "requires_confirmation": False,
        "accessibility": "Can be done seated; no movement required.",
    },
    {
        "id": "slow_breathing",
        "name": "Slow paced breathing",
        "category": "breathing",
        "needs": ["relaxation", "restless", "break"],
        "default_duration_seconds": 120,
        "min_duration_seconds": 60,
        "max_duration_seconds": 600,
        "instructions": "Breathe in for 4s and out for 6s, keeping it smooth.",
        "safety_notes": "Return to natural breathing if uncomfortable.",
        "requires_confirmation": False,
        "accessibility": "Seated or lying down.",
    },
    {
        "id": "quiet_pause",
        "name": "Quiet pause",
        "category": "meditation",
        "needs": ["relaxation", "focus", "break", "tiredness"],
        "default_duration_seconds": 180,
        "min_duration_seconds": 60,
        "max_duration_seconds": 900,
        "instructions": "Sit comfortably and rest attention on your breathing.",
        "safety_notes": "Optional; stop if you become uncomfortable.",
        "requires_confirmation": False,
        "accessibility": "Eyes can stay open if preferred.",
    },
    {
        "id": "body_scan",
        "name": "Short body scan",
        "category": "meditation",
        "needs": ["relaxation", "restless", "tiredness"],
        "default_duration_seconds": 240,
        "min_duration_seconds": 120,
        "max_duration_seconds": 900,
        "instructions": "Move attention slowly from feet to head, noticing sensations.",
        "safety_notes": "Keep attention gentle; stop if distressing.",
        "requires_confirmation": False,
        "accessibility": "Seated or lying down.",
    },
    {
        "id": "neck_shoulder_stretch",
        "name": "Neck and shoulder stretch",
        "category": "stretching",
        "needs": ["restless", "tiredness", "break", "focus"],
        "default_duration_seconds": 120,
        "min_duration_seconds": 60,
        "max_duration_seconds": 300,
        "instructions": "Slow, gentle neck rolls and shoulder shrugs within comfort.",
        "safety_notes": "Do not force range of motion; stop if painful.",
        "requires_confirmation": False,
        "accessibility": "Can be done seated.",
    },
    {
        "id": "seated_stretch",
        "name": "Seated stretch",
        "category": "stretching",
        "needs": ["restless", "break", "focus"],
        "default_duration_seconds": 120,
        "min_duration_seconds": 60,
        "max_duration_seconds": 300,
        "instructions": "Reach, twist, and stretch gently while seated.",
        "safety_notes": "Stay within a comfortable range.",
        "requires_confirmation": False,
        "accessibility": "Designed for seated use; no floor space needed.",
    },
    {
        "id": "gentle_yoga",
        "name": "Gentle yoga sequence",
        "category": "yoga",
        "needs": ["restless", "relaxation", "tiredness"],
        "default_duration_seconds": 300,
        "min_duration_seconds": 120,
        "max_duration_seconds": 900,
        "instructions": "A short sequence of gentle standing and floor poses.",
        "safety_notes": "Skip poses that cause pain; use support as needed.",
        "requires_confirmation": False,
        "accessibility": "Chair-based variations available.",
    },
    {
        "id": "short_walk",
        "name": "Short walk",
        "category": "movement",
        "needs": ["restless", "focus", "tiredness", "break"],
        "default_duration_seconds": 300,
        "min_duration_seconds": 120,
        "max_duration_seconds": 1200,
        "instructions": "Walk at an easy pace, ideally outdoors or to a window.",
        "safety_notes": "Choose a safe route; stop if unwell.",
        "requires_confirmation": False,
        "accessibility": "Replace with seated movement if walking is difficult.",
    },
    {
        "id": "screen_break",
        "name": "Screen break",
        "category": "break",
        "needs": ["break", "focus", "tiredness", "relaxation", "restless"],
        "default_duration_seconds": 120,
        "min_duration_seconds": 30,
        "max_duration_seconds": 1800,
        "instructions": "Step away from screens; rest your eyes and stretch.",
        "safety_notes": "Take a break from any activity that feels uncomfortable.",
        "requires_confirmation": False,
        "accessibility": "No equipment required.",
    },
    {
        "id": "hydration_reminder",
        "name": "Hydration break",
        "category": "hydration",
        "needs": ["break", "tiredness", "focus"],
        "default_duration_seconds": 60,
        "min_duration_seconds": 30,
        "max_duration_seconds": 300,
        "instructions": "Drink some water and pause before returning to work.",
        "safety_notes": "User-confirmed; not detected by sensors.",
        "requires_confirmation": True,
        "accessibility": "No equipment required.",
    },
]


# ── Guided session playback (step-by-step, timed guidance) ──────────
# How an activity becomes a guided, timed session (app/activities/guide.py).
# Breathing activities expand a pattern of inhale/hold/exhale phases into
# repeated cycles; other activities split their instruction text into timed
# steps.  "Patterns" are labelled breathing paces the UI can offer, and
# "activity_patterns" sets which pace each breathing activity defaults to.
GUIDED = {
    "countdown_seconds": 3,  # "get ready" lead-in before the first step
    "default_pattern": "box",
    "patterns": {
        "box": {
            "label": "Box breathing (4-4-4-4)",
            "phases": [
                {"kind": "inhale", "label": "Breathe in", "seconds": 4},
                {"kind": "hold", "label": "Hold", "seconds": 4},
                {"kind": "exhale", "label": "Breathe out", "seconds": 4},
                {"kind": "hold", "label": "Hold", "seconds": 4},
            ],
        },
        "calm": {
            "label": "Calm breathing (4 in / 6 out)",
            "phases": [
                {"kind": "inhale", "label": "Breathe in", "seconds": 4},
                {"kind": "exhale", "label": "Breathe out", "seconds": 6},
            ],
        },
        "quick": {
            "label": "Quick breathing (2 in / 2 out)",
            "phases": [
                {"kind": "inhale", "label": "Breathe in", "seconds": 2},
                {"kind": "exhale", "label": "Breathe out", "seconds": 2},
            ],
        },
    },
    "activity_patterns": {
        "box_breathing": "box",
        "slow_breathing": "calm",
    },
}


# ── Recommendation engine (Phase A rules / Phase B personalization) ──
# Scores combine student-selected need, available time, preferences, and
# (when available) per-student activity history.  Weights and versions
# are recorded with every recommendation.  No stress thresholds exist:
# the student selects the need, and physiology is never used to label a
# student's mental state.
RECOMMENDATION = {
    "engine_version": "rules-v1",
    "personalized_engine_version": "rules-personalized-v1",
    "max_alternatives": 3,
    # Score weights (Phase A, rule-based).
    "weight_need_fit": 1.0,
    "weight_time_fit": 0.5,
    "weight_preference_fit": 0.4,
    "weight_history": 0.6,
    # Neutral prior used before a student has enough history.
    "history_prior_score": 0.5,
}


# ── Personalization (Phase B, per-student outcome history) ──────────
# Activity rankings are adjusted from accumulated individual outcomes.
# Observations are shrunk toward a neutral prior so a single session
# cannot dominate, and physiological evidence is only counted when the
# sensor windows pass quality checks.
PERSONALIZATION = {
    "profile_version": "personalization-v1",
    "prior_score": 0.5,                   # neutral score before history
    "prior_weight": 3.0,                  # shrinkage strength (pseudo-observations)
    "min_observations": 2,                # below this, keep the neutral prior
    "subjective_weight": 1.0,             # weight of subjective feedback
    "physiological_weight": 0.5,          # weight of reliable sensor response
}


# ── Model 2 advisor (helpfulness predictor, Phase C) ────────────────
# Model 2 predicts how helpful an activity is likely to be for THIS
# student given the Model 1 sensor-pattern category (NORMAL / MEDIUM /
# NOT_NORMAL), the student-selected need, the activity, and the
# student's own past outcomes.  Policy constraints (docs/
# RECOMMENDATION_ENGINE.md):
#   - The student-selected need stays primary.  Model 2 only re-ranks
#     activities that already fit the selected need and available time;
#     the state is a context signal, never a diagnosis or a need.
#   - Without a state, a state below the confidence floor, or a missing
#     artifact, the engine falls back to Phase A/B behaviour exactly.
#   - Blend weight caps how far Model 2 may move a score; every logged
#     recommendation records the method and the state context used.
MODEL2 = {
    "engine_version": "rules-model2blend-v1",
    "blend_weight": 0.4,                  # max influence of Model 2 on a score
    "state_labels": ("NORMAL", "MEDIUM", "NOT_NORMAL"),
    "min_state_confidence": 0.4,          # below this, ignore the state
    # Neutral priors used before the student has enough history.
    "prior_score": 0.5,
    "prior_weight": 3.0,
    # Time feature: available time is normalized by this cap and clipped.
    "time_cap_seconds": 900,
    # Artifacts (relative to model_training/artifacts; env overrides win).
    "artifact_filename": "activity_helpfulness_regressor.joblib",
    "artifact_env_var": "MINDMITRA_MODEL2_ARTIFACT",
    "state_artifact_filename": "mindmitra_state_classifier.joblib",
    "state_artifact_env_var": "MINDMITRA_MODEL1_ARTIFACT",
}


# ── Response analysis (pre/post comparison) ─────────────────────────
# Subjective feedback and physiological response are computed and stored
# separately.  A physiological change is an observation, not proof that
# the activity caused an improvement.
RESPONSE = {
    "analysis_version": "response-v1",
    "min_window_samples": 3,              # samples needed per window
}
