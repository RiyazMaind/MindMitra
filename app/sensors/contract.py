"""
MindMitra - ESP32 Serial Data Contract
=======================================
Versioned description of the CSV stream emitted by the ESP32 firmware.

The current combined firmware emits 11 comma-separated fields in a fixed
order.  Any change to field order or meaning must bump CONTRACT_VERSION
so that stored sessions stay interpretable.

See docs/DATA_CONTRACT.md for the human-readable specification.
"""

from __future__ import annotations

from typing import Tuple

# Increment this whenever the field order or field meaning changes.
CONTRACT_VERSION = "esp32-11field-v1"

# Field order matches the firmware output exactly.
FIELDS: Tuple[str, ...] = (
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
)

# Fields the parser reads as integers (raw sensor counts / boot millis).
INTEGER_FIELDS: Tuple[str, ...] = ("time_ms", "ir", "gsr_adc")

# Fields the parser reads as floats (estimates and provisional-scaled values).
FLOAT_FIELDS: Tuple[str, ...] = (
    "bpm",
    "ax",
    "ay",
    "az",
    "gx",
    "gy",
    "gz",
    "accel_magnitude",
)

# The exact header row the firmware prints before data rows.
HEADER_ROW = ",".join(FIELDS)
