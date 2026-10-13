"""Simulator -> ESP32-contract adapter.

The synthetic :class:`~app.sensors.models.SensorReading` format (BPM, GSR
in microsiemens, motion in g) predates the versioned ESP32 CSV contract.
This adapter maps a simulated reading onto the ESP32 fields so a single
capture pipeline (``app.processing.quality`` / ``app.processing.features``)
can run with or without hardware.

The mapping is a documented *software-test* transform, not a physiological
model (docs/DATA_CONTRACT.md, docs/SENSOR_PROCESSING.md):

    - ``time_ms``  : milliseconds since the first sample of the window.
    - ``ir``       : a fixed plausible PPG IR count; carries no physiology.
    - ``bpm``      : the simulated heart rate, treated as the firmware BPM
      estimate (``None`` when non-positive).
    - ``gsr_adc``  : ``round(gsr_uS * GSR_ADC_PER_US)`` clamped to the 12-bit
      range; provisional and uncalibrated, exactly like real GSR counts.
    - ``ax``/``ay``/``az``: gravity on Z plus motion on X, so the vector
      magnitude stays consistent and movement variability is preserved.
    - gyroscope    : zero, because the simulator does not model rotation.

Downstream flags (``bpm_firmware_estimate_unvalidated``,
``gsr_adc_uncalibrated``, ``motion_sensor_scale_unverified``) still apply.
"""

from __future__ import annotations

import math
from datetime import timezone
from typing import List, Optional, Sequence

from app.sensors.models import SensorReading
from app.sensors.parser import RawReading
from app.sensors.simulator import SensorSimulator

# Provisional linear scale from simulated microsiemens to 12-bit ADC counts.
# Chosen so the simulator's 4-8.5 uS range lands mid-scale (well clear of the
# rails) for software tests only.
GSR_ADC_PER_US = 100.0

# Fixed plausible PPG IR count (MAX30102 IR is an 18-bit raw sample).
IR_COUNT = 90_000

# Standard gravity (m/s^2) used as the stationary accelerometer baseline.
GRAVITY = 9.81

_GSR_ADC_MIN = 0
_GSR_ADC_MAX = 4095


def to_raw_readings(
    readings: Sequence[SensorReading],
    *,
    session_id: str = "",
    start_time_ms: int = 0,
    device: Optional[str] = None,
    firmware_version: Optional[str] = None,
) -> List[RawReading]:
    """Convert simulated readings into ESP32-contract ``RawReading`` objects."""
    if not readings:
        return []

    origin = readings[0].timestamp
    converted: List[RawReading] = []
    for reading in readings:
        delta_ms = int(round((reading.timestamp - origin).total_seconds() * 1000))

        bpm = float(reading.heart_rate)
        gsr_adc = int(round(float(reading.gsr) * GSR_ADC_PER_US))
        gsr_adc = max(_GSR_ADC_MIN, min(_GSR_ADC_MAX, gsr_adc))

        motion = max(0.0, float(reading.motion))
        ax = motion * GRAVITY
        az = GRAVITY
        accel_magnitude = math.sqrt(ax * ax + az * az)

        received = reading.timestamp
        if received.tzinfo is None:
            received = received.replace(tzinfo=timezone.utc)

        converted.append(
            RawReading(
                time_ms=start_time_ms + delta_ms,
                ir=IR_COUNT,
                bpm=bpm if bpm > 0 else None,
                gsr_adc=gsr_adc,
                ax=ax,
                ay=0.0,
                az=az,
                gx=0.0,
                gy=0.0,
                gz=0.0,
                accel_magnitude=accel_magnitude,
                received_at_utc=received,
                session_id=session_id,
                firmware_version=firmware_version,
                device=device,
            )
        )

    return converted


def simulate_raw_readings(
    scenario: str,
    *,
    duration_seconds: float,
    sampling_rate_hz: int,
    seed: Optional[int] = None,
    session_id: str = "",
    start_time_ms: int = 0,
    device: Optional[str] = "Simulator",
    firmware_version: Optional[str] = None,
) -> List[RawReading]:
    """Generate one simulated window and return it in contract form."""
    simulator = SensorSimulator(
        scenario=scenario,
        seed=seed,
        sampling_rate_hz=sampling_rate_hz,
        duration_seconds=duration_seconds,
    )
    return to_raw_readings(
        simulator.generate(),
        session_id=session_id,
        start_time_ms=start_time_ms,
        device=device,
        firmware_version=firmware_version,
    )


def raw_reading_to_line(reading: RawReading) -> str:
    """Serialise a :class:`RawReading` back to the 11-field CSV contract.

    The inverse of :func:`app.sensors.parser.parse_line`, used to feed the
    dashboard's parser with a synthetic stream.  ``None`` fields are emitted
    as empty (one way to represent "missing"), never as zeros.
    """
    def _fmt(value, decimals: int) -> str:
        if value is None:
            return ""
        return f"{float(value):.{decimals}f}"

    return ",".join(
        [
            str(int(reading.time_ms)),
            str(int(reading.ir)),
            _fmt(reading.bpm, 2),
            str(int(reading.gsr_adc)),
            _fmt(reading.ax, 4),
            _fmt(reading.ay, 4),
            _fmt(reading.az, 4),
            _fmt(reading.gx, 3),
            _fmt(reading.gy, 3),
            _fmt(reading.gz, 3),
            _fmt(reading.accel_magnitude, 4),
        ]
    )
