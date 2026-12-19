"""MindMitra v0.1 - Sensors module.

Data sources and the normalized reading model.

    - ``SensorReading`` / ``SensorSimulator``: synthetic data for
      pipeline development when hardware is unavailable.
    - ESP32 ingestion: ``parse_line``, ``SerialSource``,
      ``IngestionCollector`` and ``RawCsvStore`` collect and persist raw
      CSV data from live hardware (or a replay file).
"""

from app.sensors.models import SensorReading
from app.sensors.simulator import SensorSimulator
from app.sensors.simulated import simulate_raw_readings, to_raw_readings
from app.sensors.capture import (
    CaptureError,
    CaptureResult,
    CaptureSource,
    BleCapture,
    SerialCapture,
    SimulatorCapture,
    capture_readings,
    list_serial_ports,
)
from app.sensors.contract import CONTRACT_VERSION, FIELDS
from app.sensors.parser import (
    ParseOutcome,
    ParseStatus,
    RawReading,
    parse_line,
)
from app.sensors.sources import (
    BleSource,
    FileSource,
    IterableSource,
    ReadingSource,
    SerialSource,
    open_source,
)
from app.sensors.storage import (
    ERROR_COLUMNS,
    READING_COLUMNS,
    RawCsvStore,
)
from app.sensors.collector import (
    IngestionCollector,
    SessionSummary,
    new_session_id,
)

__all__ = [
    # simulator
    "SensorReading",
    "SensorSimulator",
    "simulate_raw_readings",
    "to_raw_readings",
    # capture sources
    "CaptureError",
    "CaptureResult",
    "CaptureSource",
    "BleCapture",
    "SerialCapture",
    "SimulatorCapture",
    "capture_readings",
    "list_serial_ports",
    # contract + parser
    "CONTRACT_VERSION",
    "FIELDS",
    "ParseOutcome",
    "ParseStatus",
    "RawReading",
    "parse_line",
    # sources
    "BleSource",
    "FileSource",
    "IterableSource",
    "ReadingSource",
    "SerialSource",
    "open_source",
    # storage
    "ERROR_COLUMNS",
    "READING_COLUMNS",
    "RawCsvStore",
    # collector
    "IngestionCollector",
    "SessionSummary",
    "new_session_id",
]
