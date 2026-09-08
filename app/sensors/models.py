"""
MindMitra v0.1 - Sensor Models
================================
Data structures for sensor readings.

This module defines the standard format for a single sensor reading.
It is designed so that real ESP32 data can later be mapped into the
same structure without changing downstream modules.

IMPORTANT: This is a software test simulator format, NOT medically
accurate physiological data.
"""

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class SensorReading:
    """
    A single timestamped reading from the sensor suite.

    Fields:
        timestamp: When the reading was taken (ISO 8601 datetime).
        heart_rate: Heart rate in beats per minute (BPM).
                   Generated from MAX30102 PPG sensor on ESP32.
        gsr: Galvanic Skin Response in microsiemens (µS).
            Generated from GSR/EDA sensor on ESP32.
        motion: Composite motion magnitude (g-force units).
               Generated from MPU6050 accelerometer on ESP32.
               Values near 0 = still; higher values = more movement.

    Design notes:
        - Only the fields that the ESP32 hardware will provide are included.
        - Downstream modules (signal processing, state detection) will
          consume this structure without modification.
        - No physiological interpretation is embedded here.
    """

    timestamp: datetime
    heart_rate: float  # BPM
    gsr: float  # µS (microsiemens)
    motion: float  # g-force magnitude

    def to_dict(self) -> dict:
        """Convert to a dictionary for serialization."""
        return {
            "timestamp": self.timestamp.isoformat(),
            "heart_rate": self.heart_rate,
            "gsr": self.gsr,
            "motion": self.motion,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "SensorReading":
        """Reconstruct a SensorReading from a dictionary."""
        ts = data["timestamp"]
        if isinstance(ts, str):
            ts = datetime.fromisoformat(ts)
        return cls(
            timestamp=ts,
            heart_rate=float(data["heart_rate"]),
            gsr=float(data["gsr"]),
            motion=float(data["motion"]),
        )
