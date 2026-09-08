"""
MindMitra v0.1 - Configuration
================================
Centralized configuration for the MindMitra project.
"""

# Project metadata
PROJECT_NAME = "MindMitra"
VERSION = "0.1"

# Sensor configuration
SENSOR_SOURCE = "simulator"  # Options: "simulator", "esp32"

# Database configuration
DATABASE_PATH = "data/mindmitra.db"

# Simulation configuration (placeholder for v0.1)
SIMULATION = {
    "enabled": True,
    "duration_seconds": 300,  # 5 minutes
    "sampling_rate_hz": 50,
    "noise_level": 0.1,
}

# Future ESP32 configuration (placeholder)
ESP32 = {
    "port": "COM3",  # Windows default
    "baud_rate": 115200,
    "timeout": 1,
}

# Signal processing defaults (placeholder)
SIGNAL_PROCESSING = {
    "window_size": 10,
    "filter_cutoff": 5.0,
    "artifact_threshold": 0.5,
}

# Recommendation engine defaults (placeholder)
RECOMMENDATION = {
    "stress_threshold_low": 0.3,
    "stress_threshold_high": 0.7,
    "cooldown_minutes": 10,
}
