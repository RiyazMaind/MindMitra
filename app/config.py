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


# ── Future ESP32 configuration (placeholder) ────────────────────────
ESP32 = {
    "port": "COM3",  # Windows default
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


# ── Recommendation engine defaults (placeholder) ────────────────────
RECOMMENDATION = {
    "stress_threshold_low": 0.3,
    "stress_threshold_high": 0.7,
    "cooldown_minutes": 10,
}
