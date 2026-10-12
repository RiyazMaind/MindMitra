"""
Integration tests for windowed feature extraction (Phase 3).
============================================================
Exercises the composition: raw CSV store -> feature loader -> window
extraction -> feature report, plus the CLI.  Confirms raw data is left
unchanged and results are deterministic.
"""

import csv
import os
from datetime import datetime, timezone

import pytest

from app.processing.features import (
    WINDOW_FEATURE_COLUMNS,
    compute_windows,
    load_raw_readings,
    run_features_on_csv,
)
from app.processing.features_cli import main
from app.processing.quality import load_raw_readings as quality_load_raw_readings
from app.sensors.collector import IngestionCollector
from app.sensors.parser import parse_line
from app.sensors.sources import FileSource
from app.sensors.storage import RawCsvStore

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "esp32_sample.csv")

TS = datetime(2026, 10, 12, 12, 0, 0, tzinfo=timezone.utc)

# 8 synthetic rows: first 4 quiet, last 4 include a movement burst and a
# GSR rise.  accel_magnitude is kept consistent with the axis vector.
ROWS = [
    "1000,118000,70,500,0,0,9.81,0,0,0,9.81",
    "1020,118100,71,505,0,0,9.82,0.01,0,0,9.82",
    "1040,118200,69,510,0,0,9.80,0,0.01,0,9.80",
    "1060,118150,72,515,0,0,9.81,0,0,0,9.81",
    "1080,118300,88,700,0,0,13.0,0.5,0,0,13.0",
    "1100,118500,90,720,0,0,6.0,-0.5,0.2,0,6.0",
    "1120,118400,73,520,0,0,9.81,0,0,0,9.81",
    "1140,118200,74,525,0,0,9.80,0,0,0,9.80",
]


def _write_raw(tmp_path, session_id="sess-feat", lines=ROWS):
    store = RawCsvStore(str(tmp_path), session_id=session_id)
    with store:
        for line in lines:
            reading = parse_line(
                line, received_at_utc=TS, session_id=session_id,
                firmware_version="fw-1", device="ESP32-S3",
            ).reading
            store.write_reading(reading)
    return store


def _read(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


class TestLoadAndWindows:
    def test_load_readings(self, tmp_path):
        store = _write_raw(tmp_path)
        readings = load_raw_readings(store.readings_path)
        assert len(readings) == 8
        assert readings[0].time_ms == 1000
        assert readings[0].bpm == 70.0

    def test_windows_split_and_metadata(self, tmp_path):
        store = _write_raw(tmp_path)
        readings = load_raw_readings(store.readings_path)
        windows = compute_windows(readings, window_size=4)
        assert [w.meta.n_total for w in windows] == [4, 4]
        assert windows[0].meta.start_time_ms == 1000
        assert windows[0].meta.end_time_ms == 1060
        assert windows[1].meta.start_time_ms == 1080
        assert windows[1].meta.end_time_ms == 1140

    def test_window_heart_rate(self, tmp_path):
        store = _write_raw(tmp_path)
        windows = compute_windows(load_raw_readings(store.readings_path), window_size=4)
        assert windows[0].heart_rate.median_bpm.value == pytest.approx(70.5)
        assert windows[1].heart_rate.median_bpm.value == pytest.approx(81.0)

    def test_movement_detected_only_in_burst_window(self, tmp_path):
        store = _write_raw(tmp_path)
        windows = compute_windows(load_raw_readings(store.readings_path), window_size=4)
        assert windows[0].accel.movement_detected.value == 0.0
        assert windows[1].accel.movement_detected.value == 1.0
        assert windows[1].quality.movement_contaminated is True

    def test_gsr_baseline_relative_change(self, tmp_path):
        store = _write_raw(tmp_path)
        readings = load_raw_readings(store.readings_path)
        baseline = readings[:4]
        windows = compute_windows(readings, window_size=4, baseline_readings=baseline)
        assert windows[0].gsr.baseline_adc.value == pytest.approx(507.5)
        assert windows[0].gsr.delta_adc.value == pytest.approx(0.0)
        assert windows[1].gsr.baseline_adc.value == pytest.approx(507.5)
        assert windows[1].gsr.delta_adc.value == pytest.approx(105.0)
        assert windows[1].gsr.relative_change.value == pytest.approx(105.0 / 507.5)

    def test_quality_summary_no_missing(self, tmp_path):
        store = _write_raw(tmp_path)
        windows = compute_windows(load_raw_readings(store.readings_path), window_size=4)
        assert windows[0].quality.missing_fraction.value == 0.0
        assert windows[0].quality.bpm_availability.value == 1.0


class TestReport:
    def test_run_writes_report(self, tmp_path):
        store = _write_raw(tmp_path)
        output = str(tmp_path / "report.features.csv")
        windows = run_features_on_csv(store.readings_path, output, window_size=4)
        assert os.path.exists(output)
        assert len(windows) == 2
        rows = _read(output)
        assert list(rows[0].keys()) == WINDOW_FEATURE_COLUMNS
        assert len(rows) == 2

    def test_report_values(self, tmp_path):
        store = _write_raw(tmp_path)
        output = str(tmp_path / "report.features.csv")
        run_features_on_csv(store.readings_path, output, window_size=4)
        rows = _read(output)
        assert rows[0]["session_id"] == "sess-feat"
        assert float(rows[1]["hr_median_bpm"]) == pytest.approx(81.0)
        assert rows[1]["movement_contaminated"] == "1"
        assert "motion_sensor_scale_unverified" in rows[0]["flags"]

    def test_raw_input_unchanged(self, tmp_path):
        store = _write_raw(tmp_path)
        with open(store.readings_path, "rb") as f:
            before = f.read()
        run_features_on_csv(store.readings_path, str(tmp_path / "r.features.csv"))
        with open(store.readings_path, "rb") as f:
            after = f.read()
        assert before == after

    def test_deterministic_output(self, tmp_path):
        store = _write_raw(tmp_path)
        out1 = str(tmp_path / "a.features.csv")
        out2 = str(tmp_path / "b.features.csv")
        run_features_on_csv(store.readings_path, out1, window_size=4)
        run_features_on_csv(store.readings_path, out2, window_size=4)
        with open(out1, "rb") as f:
            data1 = f.read()
        with open(out2, "rb") as f:
            data2 = f.read()
        assert data1 == data2


class TestCli:
    def test_main_writes_default_report(self, tmp_path):
        store = _write_raw(tmp_path)
        rc = main(["--input", store.readings_path, "--window-size", "4"])
        assert rc == 0
        assert os.path.exists(store.readings_path + ".features.csv")

    def test_main_rejects_missing_input(self, tmp_path):
        with pytest.raises(SystemExit):
            main(["--input", str(tmp_path / "nope.csv")])

    def test_main_rejects_bad_window_size(self, tmp_path):
        store = _write_raw(tmp_path)
        with pytest.raises(SystemExit):
            main(["--input", store.readings_path, "--window-size", "0"])


class TestFixturePipeline:
    def test_fixture_pipeline_excludes_nan_bpm(self, tmp_path):
        store = RawCsvStore(str(tmp_path), session_id="sess-fix")
        collector = IngestionCollector(
            FileSource(FIXTURE), store, session_id="sess-fix"
        )
        collector.run()

        readings = quality_load_raw_readings(store.readings_path)
        windows = compute_windows(readings, window_size=50)
        assert len(windows) == 1
        # 4 valid rows; the nan-bpm row is excluded from the beat count.
        assert windows[0].heart_rate.valid_beat_count.value == 3.0
        assert "bpm_firmware_estimate_unvalidated" in windows[0].heart_rate.median_bpm.flags
        # Motion features always carry the provisional-scale caveat.
        assert "motion_sensor_scale_unverified" in windows[0].accel.magnitude_mean.flags
        # Raw data is still intact after feature extraction.
        assert len(_read(store.readings_path)) == 4
