# Development Setup

This guide assumes the existing repository uses `backend/`, `frontend/`, and `docs/`. Adapt commands only when the actual repository differs.

## Hardware development

- ESP32-S3 connected by USB.
- MAX30102, GSR/EDA module, and motion sensor wired according to the current bench setup.
- Arduino IDE or the existing ESP32 firmware workflow.
- Close Arduino Serial Monitor before running a Python serial collector; a COM port is generally owned by one process at a time.

## Python backend

Recommended: Python 3.x in a virtual environment.

PowerShell from the repository root:

```powershell
cd backend
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
```

Install project dependencies from the repository's existing `requirements.txt` if present. Core planned libraries include `pyserial`, `numpy`, `pandas`, `scipy`, and later `scikit-learn`. Do not add a dependency until a module needs it.

## Serial port

1. Check **Device Manager → Ports (COM & LPT)** for the ESP32 COM port.
2. Use the baud rate configured in firmware (currently `115200`).
3. Close any other serial monitor before starting ingestion.
4. Verify the firmware header and number of CSV fields before recording data.

## Frontend

The current project context describes a Next.js 15 + TypeScript + Tailwind + shadcn/ui frontend. Follow the existing `package.json` scripts rather than assuming new scripts exist. A frontend should consume backend-produced data through a local interface; initial sensor ingestion can be tested without the UI.

## Recommended development order

1. Collect serial data to CSV.
2. Add parser and schema validation tests using saved sample rows.
3. Add persistent raw-data storage.
4. Add signal-quality flags and derived features.
5. Add a small live dashboard.
6. Add baseline and state logic.
7. Add recommendation and activity session tracking.
8. Add response analysis and personalization.

## Secrets and privacy

Do not commit personal/student sensor data, real identifiers, `.env` files, or local database files. Use synthetic or anonymized records for tests and demos.
