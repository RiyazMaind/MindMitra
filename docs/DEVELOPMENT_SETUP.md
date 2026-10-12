# Development Setup

MindMitra is a single Python package under `app/`, with tests under `tests/` and documentation under `docs/`. There is no separate `backend/`, `frontend/`, or JavaScript build for the initial laptop prototype.

## Hardware development

- ESP32-S3 connected by USB.
- MAX30102 (PPG), MPU6050/MPU6500-compatible motion sensor, and a GSR/EDA
  analog module wired according to the bench setup.
- Reference firmware: **`firmware/esp32_s3_mindmitra/`** (Arduino IDE or
  PlatformIO). Build/flash steps, wiring, GPIO/ADC constraints, the serial
  protocol, and the diagnostics channel are documented in
  `firmware/esp32_s3_mindmitra/README.md`.
- Before wiring, verify your board's GPIO mapping and use an **ADC1** pin
  (GPIO1–GPIO10 on the ESP32-S3) for GSR; adjust `config.h` to match.
- Close the Arduino Serial Monitor before running a Python serial collector; a
  COM port is generally owned by one process at a time.
- The firmware output format is covered by `tests/test_firmware_output.py`; the
  device itself has **not** been verified end-to-end in this repository yet.

## Python setup

Recommended: Python 3.x in a virtual environment, from the repository root.

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

```bash
# Linux/Mac
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Dependencies (`requirements.txt`): `numpy`, `pandas`, `scipy`, `scikit-learn`, `pyserial`, `pytest`, `streamlit`. Core runtime modules use the standard library (`sqlite3`, `csv`, `statistics`). The only added runtime UI dependency is `streamlit`, used solely by `app/dashboard/`; the dashboard's orchestration (`app/dashboard/service.py`) imports no UI framework and stays unit-testable. Do not add a dependency until a module needs it; Phase C is the only expected ML dependency.

## Serial port

1. Check **Device Manager → Ports (COM & LPT)** for the ESP32 COM port.
2. The default port is `app.config.ESP32["port"]` (currently `COM6`, the bench port known to work with the reference firmware). Change it there for your machine; the ingest CLI (`--port`) and the dashboard both accept a different port at runtime.
3. Use the baud rate configured in firmware (default `115200`; configurable in the dashboard).
4. Close any other serial monitor before starting ingestion.
5. The parser tolerates spaces after commas and recognises a spaced header; header/`nan`/missing/malformed handling is covered by `tests/test_sensor_parser.py` and `tests/test_firmware_output.py` (`docs/DATA_CONTRACT.md`).

## Running the prototype

```bash
python -m app.sensors.simulator    # simulator demo
python -m app.sensors.ingest --source serial --port COM6 --duration 180
python -m app.processing.quality_cli  --input data/raw/<session_id>.csv
python -m app.processing.features_cli --input data/raw/<session_id>.csv
python -m app.main                 # application entry point
streamlit run app/dashboard/app.py # local closed-loop dashboard (or: python -m app.dashboard)
pytest tests/ -v                   # verification command
```

### Live readings dashboard

The Streamlit dashboard is a live readout of the raw device stream: it opens
`app.config.ESP32["port"]` (default `COM6`) at the configured baud rate
(`115200`) and shows a table of rows exactly as received, updating as data
arrives. There are no on-screen inputs or questions. Override the port/baud
without a UI via the `MINDMITRA_PORT` / `MINDMITRA_BAUD` environment variables.
A blank cell is a missing/non-finite value stored as null, never a zero. If the
device disconnects, the view reports the error and reconnects rather than
inventing values.

Note: `SerialCapture`/`SerialSource` parsing is unit-tested with injected fakes
and the firmware's output format is tested, but neither has been verified against
a physical ESP32-S3 in this repository.

## Recommended development order

1. Collect serial data to CSV.
2. Validate parsing and quality on saved sample rows.
3. Extract windowed features.
4. Configure needs and the activity catalogue.
5. Exercise the Phase A recommendation engine.
6. Capture pre/post windows and analyze responses.
7. Log sessions/responses and build personalization profiles.
8. Add a lightweight dashboard and offline evaluation.

## Secrets and privacy

Do not commit personal/student sensor data, real identifiers, `.env` files, or local database files. Use synthetic or anonymized records for tests and demos. `data/raw/`, `data/processed/`, and `*.db` are gitignored.
