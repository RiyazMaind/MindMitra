# Development Setup

MindMitra is a single Python package under `app/`, with tests under `tests/` and documentation under `docs/`. There is no separate `backend/`, `frontend/`, or JavaScript build for the initial laptop prototype.

## Hardware development

- ESP32-S3 connected by USB.
- MAX30102, GSR/EDA module, and motion sensor wired according to the current bench setup.
- Arduino IDE or the existing ESP32 firmware workflow.
- Close the Arduino Serial Monitor before running a Python serial collector; a COM port is generally owned by one process at a time.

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
2. Use the baud rate configured in firmware (currently `115200`).
3. Close any other serial monitor before starting ingestion.
4. Verify the firmware header and number of CSV fields before recording data (`docs/DATA_CONTRACT.md`).

## Running the prototype

```bash
python -m app.sensors.simulator    # simulator demo
python -m app.sensors.ingest --source serial --port COM3 --duration 180
python -m app.processing.quality_cli  --input data/raw/<session_id>.csv
python -m app.processing.features_cli --input data/raw/<session_id>.csv
python -m app.main                 # application entry point
streamlit run app/dashboard/app.py # local closed-loop dashboard (or: python -m app.dashboard)
pytest tests/ -v                   # verification command
```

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
