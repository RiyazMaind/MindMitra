"""Central configuration for MindMitra Model 1 training.

Every path in this module is resolved relative to this file, so the notebook
works on any machine without absolute, machine-specific paths.

Optional environment overrides:
    MINDMITRA_DATASET_PATH  -> full path to the input CSV
    MINDMITRA_ARTIFACTS_DIR -> directory where model artifacts are written
"""

from __future__ import annotations

import os
from pathlib import Path

# Project root: the model_training/ folder that contains this file.
PROJECT_ROOT = Path(__file__).resolve().parent

# --- Paths (relative to the project) ---
DATA_DIR = PROJECT_ROOT / "data"
NOTEBOOKS_DIR = PROJECT_ROOT / "notebooks"
ARTIFACTS_DIR = Path(
    os.environ.get("MINDMITRA_ARTIFACTS_DIR", str(PROJECT_ROOT / "artifacts"))
)

DATASET_FILENAME = "mindmitra_sensor_3class_synthetic.csv"
DATASET_PATH = Path(
    os.environ.get("MINDMITRA_DATASET_PATH", str(DATA_DIR / DATASET_FILENAME))
)

# --- Dataset contract ---
TIMESTAMP_COLUMN = "time_ms"
TARGET_COLUMN = "label"
EXPECTED_COLUMNS = [
    "time_ms",
    "ir",
    "bpm",
    "gsr_adc",
    "ax",
    "ay",
    "az",
    "gx",
    "gy",
    "gz",
    "accel_magnitude",
    "label",
]
CLASS_LABELS = ["NORMAL", "MEDIUM", "NOT_NORMAL"]

# Candidate input features (roadmap Phase 4); time_ms and label excluded.
CANDIDATE_FEATURES = [
    "ir",
    "bpm",
    "gsr_adc",
    "ax",
    "ay",
    "az",
    "gx",
    "gy",
    "gz",
    "accel_magnitude",
]


def ensure_directories() -> None:
    """Create the folders the notebook writes to."""
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
