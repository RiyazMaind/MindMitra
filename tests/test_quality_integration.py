"""
Integration tests for sensor data quality (Phase 2).
====================================================
Exercises the composition: raw CSV store -> quality loader -> checks ->
quality report, plus the CLI.  Confirms raw data is left unchanged.
"""

import csv
import os
from datetime import datetime, timezone

from app.processing.quality import (
    QUALITY_CSV_COLUMNS,
    assess_readings,
    load_raw_readings,
    run_quality_on_csv,
)
from app.processing.quality_cli import main
from app.sensors.collector import IngestionCollector
from app.sensors.parser import parse_line
from app.sensors.sources import FileSource
from app.sensors.storage import RawCsvStore

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "esp32_sample.csv")

TS = datetime(2026, 10, 12, 12, 0, 0, tzinfo=timezone.utc)


def _write_raw(tmp_path, session_id="sess-q"):
    store = RawCsvStore(str(tmp_path), session_id=session_id)
    with store:
        rows = [
            "1000,118213,69.4,501,-0.40,-4.11,9.24,0.071,0.143,-0.044,10.13",
            "1020,118450,0,2050,-0.38,-4.09,9.21,0.070,0.140,-0.045,10.10",
            "1040,118700,nan,509,-0.41,-4.15,9.30,0.072,0.145,-0.043,10.20",
            "1060,119000,72.0,4092,-0.42,-4.20,9.35,0.075,0.150,-0.040,10.25",
        ]
        for line in rows:
            reading = parse_line(
                line, received_at_utc=TS, session_id=session_id,
                firmware_version="fw-1", device="ESP32-S3",
            ).reading
            store.write_reading(reading)
    return store


def _read(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


class TestLoadRawReadings:
    def test_round_trip_values(self, tmp_path):
        store = _write_raw(tmp_path)
        readings = load_raw_readings(store.readings_path)
        assert len(readings) == 4
        assert readings[0].bpm == 69.4
        assert readings[0].time_ms == 1000
        assert readings[0].session_id == "sess-q"
        assert readings[0].received_at_utc == TS

    def test_none_values_are_preserved(self, tmp_path):
        store = _write_raw(tmp_path)
        readings = load_raw_readings(store.readings_path)
        # Row index 2 arrived as nan -> stored blank -> loaded as None
        assert readings[2].bpm is None

    def test_quality_flags_preserved(self, tmp_path):
        store = _write_raw(tmp_path)
        readings = load_raw_readings(store.readings_path)
        assert "non_finite:bpm" in readings[2].quality_flags

    def test_raw_line_preserved(self, tmp_path):
        store = _write_raw(tmp_path)
        readings = load_raw_readings(store.readings_path)
        assert readings[0].raw_line.startswith("1000,118213,69.4")


class TestQualityReport:
    def test_run_writes_report(self, tmp_path):
        store = _write_raw(tmp_path)
        output = str(tmp_path / "report.quality.csv")
        quality = run_quality_on_csv(store.readings_path, output)
        assert os.path.exists(output)
        assert len(quality.readings) == 4
        rows = _read(output)
        assert list(rows[0].keys()) == QUALITY_CSV_COLUMNS
        assert len(rows) == 4

    def test_flags_in_report(self, tmp_path):
        store = _write_raw(tmp_path)
        output = str(tmp_path / "report.quality.csv")
        run_quality_on_csv(store.readings_path, output)
        rows = _read(output)
        # row 1: bpm == 0 -> unavailable; row 2: nan -> missing; row 3: rail high
        assert "bpm_unavailable" in rows[1]["flags"]
        assert "missing:bpm" in rows[2]["flags"]
        assert "gsr_adc_rail_high" in rows[3]["flags"]
        assert rows[3]["passed"] == "0"

    def test_raw_input_unchanged(self, tmp_path):
        store = _write_raw(tmp_path)
        with open(store.readings_path, "rb") as f:
            before = f.read()
        run_quality_on_csv(store.readings_path, str(tmp_path / "r.quality.csv"))
        with open(store.readings_path, "rb") as f:
            after = f.read()
        assert before == after


class TestCli:
    def test_main_writes_default_report(self, tmp_path):
        store = _write_raw(tmp_path)
        rc = main(["--input", store.readings_path])
        assert rc == 0
        assert os.path.exists(store.readings_path + ".quality.csv")

    def test_main_rejects_missing_input(self, tmp_path, capsys):
        import pytest

        with pytest.raises(SystemExit):
            main(["--input", str(tmp_path / "nope.csv")])


class TestFullPipeline:
    def test_fixture_pipeline_annotates_nan_row(self, tmp_path):
        store = RawCsvStore(str(tmp_path), session_id="sess-fix")
        collector = IngestionCollector(
            FileSource(FIXTURE), store, session_id="sess-fix"
        )
        collector.run()

        readings = load_raw_readings(store.readings_path)
        quality = assess_readings(readings, window_size=50)
        assert len(quality.readings) == 4
        # The nan-bpm fixture row surfaces as a missing field.
        assert any("missing:bpm" in q.flags for q in quality.readings)
        # Only 4 samples -> motion window is insufficient, but flagged not dropped.
        assert len(quality.motion_windows) == 1
        assert "insufficient_motion_samples" in quality.motion_windows[0].flags
        # Raw data is still intact after assessment.
        assert len(_read(store.readings_path)) == 4
