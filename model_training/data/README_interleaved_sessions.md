# Interleaved-session training dataset (SYNTHETIC, derived)

## File
`mindmitra_sensor_interleaved_sessions.csv`

## Why it exists
The original `mindmitra_sensor_3class_synthetic.csv` writes its three labels as
three contiguous time blocks, so a chronological 70/15/15 split puts only
`NOT_NORMAL` in validation and test (roadmap Phase 2 finding, Phase 4 decision).
This file re-lays the **same 6,000 rows** into interleaved sessions so every
chronological split contains all three classes and no session straddles a split.

## Provenance
- Generator: `model_training/generate_interleaved_dataset.py` (run: `python model_training/generate_interleaved_dataset.py`)
- Generated on: 2026-10-20
- Source: `mindmitra_sensor_3class_synthetic.csv` (sha256 `97ecf4631e2d5fd97b7e9994c3ae6716a8aaa7db3b9b4a0cb2867036f71921a8`)
- Seed: 42 · session length: 100 rows (100 s at 1 Hz) · timestamp step: 1000 ms
- Timestamps are a fresh timeline starting at the source's first timestamp;
  sessions follow each other back-to-back, so the cadence stays a uniform 1 Hz.
- Sensor values are copied unchanged: this file is a re-ordering of the source,
  not a re-generation.

## Layout

| split | rows | sessions | rows per class | sessions per class |
|---|---|---|---|---|
| train | 4200 | 42 | 1400 | 14 |
| validation | 900 | 9 | 300 | 3 |
| test | 900 | 9 | 300 | 3 |

- Total sessions: 60 ({'train': 42, 'validation': 9, 'test': 9})
- Label blocks in the file: 60 contiguous sessions
- Adjacent sessions sharing a label: 0 (session order is shuffled within each split)
- Columns: identical to the source (`time_ms, ir, bpm, gsr_adc, ax, ay, az, gx, gy, gz, accel_magnitude, label`)

## Limitations
- **Synthetic.** Every row and label comes from the original synthetic generator;
  labels are scenario tags, not validated human self-reports.
- All three splits come from the same generator and the same underlying rows, so
  low leakage risk here says nothing about real recordings.
- Perfect class balance per split is by construction, not a property of real data.
- Not a diagnostic tool: these classes do not diagnose stress or any
  medical/psychological condition, and no result from this file establishes
  real-world accuracy.
