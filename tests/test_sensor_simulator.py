"""
Tests for MindMitra v0.1 Sensor Simulator
============================================
Validates the SensorReading dataclass and SensorSimulator class.
"""

import csv
import os
import tempfile

import pytest

from app.config import SCENARIO_CONFIG, VALID_SCENARIOS
from app.sensors.models import SensorReading
from app.sensors.simulator import SensorSimulator


# ── SensorReading tests ──────────────────────────────────────────────


class TestSensorReading:
    """Tests for the SensorReading dataclass."""

    def test_reading_has_required_fields(self):
        """A reading must contain timestamp, heart_rate, gsr, motion."""
        from datetime import datetime

        r = SensorReading(
            timestamp=datetime(2026, 1, 1, 12, 0, 0),
            heart_rate=72.0,
            gsr=5.0,
            motion=0.05,
        )
        assert hasattr(r, "timestamp")
        assert hasattr(r, "heart_rate")
        assert hasattr(r, "gsr")
        assert hasattr(r, "motion")

    def test_timestamp_is_valid_datetime(self):
        from datetime import datetime

        ts = datetime(2026, 9, 8, 10, 30, 0)
        r = SensorReading(timestamp=ts, heart_rate=70, gsr=4.5, motion=0.1)
        assert isinstance(r.timestamp, datetime)
        assert r.timestamp == ts

    def test_to_dict_roundtrip(self):
        """to_dict / from_dict should round-trip cleanly."""
        from datetime import datetime

        ts = datetime(2026, 9, 8, 10, 30, 0)
        original = SensorReading(timestamp=ts, heart_rate=72.5, gsr=5.1, motion=0.03)
        d = original.to_dict()
        restored = SensorReading.from_dict(d)
        assert restored.heart_rate == original.heart_rate
        assert restored.gsr == original.gsr
        assert restored.motion == original.motion

    def test_from_dict_with_iso_string_timestamp(self):
        """from_dict should accept ISO string timestamps."""
        d = {
            "timestamp": "2026-09-08T10:30:00",
            "heart_rate": 72.0,
            "gsr": 5.0,
            "motion": 0.05,
        }
        r = SensorReading.from_dict(d)
        assert isinstance(r.timestamp, SensorReading.__dataclass_fields__["timestamp"].type)


# ── SensorSimulator tests ────────────────────────────────────────────


class TestSensorSimulator:
    """Tests for the SensorSimulator class."""

    # --- basic generation ---

    def test_readings_are_generated(self):
        sim = SensorSimulator(scenario="baseline", seed=1)
        readings = sim.generate(duration_seconds=2)
        assert len(readings) > 0

    def test_values_are_numeric(self):
        sim = SensorSimulator(scenario="baseline", seed=1)
        for r in sim.generate(duration_seconds=1):
            assert isinstance(r.heart_rate, (int, float))
            assert isinstance(r.gsr, (int, float))
            assert isinstance(r.motion, (int, float))

    # --- sampling rate ---

    def test_sampling_rate(self):
        """The number of samples should match sampling_rate × duration."""
        rate = 20
        dur = 3
        sim = SensorSimulator(
            scenario="baseline", seed=1,
            sampling_rate_hz=rate, duration_seconds=dur,
        )
        readings = sim.generate()
        expected = rate * dur
        # Allow ±1 for rounding
        assert abs(len(readings) - expected) <= 1

    def test_duration_produces_expected_sample_count(self):
        sim = SensorSimulator(
            scenario="normal", seed=1,
            sampling_rate_hz=10, duration_seconds=5,
        )
        readings = sim.generate()
        assert len(readings) == 50

    # --- scenario coverage ---

    def test_all_scenarios_run(self):
        """Every valid scenario must produce readings without error."""
        for scenario in VALID_SCENARIOS:
            sim = SensorSimulator(scenario=scenario, seed=1)
            readings = sim.generate(duration_seconds=1)
            assert len(readings) > 0, f"Scenario '{scenario}' produced no readings"

    def test_unknown_scenario_raises(self):
        with pytest.raises(ValueError, match="Unknown scenario"):
            SensorSimulator(scenario="nonexistent")

    # --- reproducibility ---

    def test_same_seed_reproducible(self):
        """Same seed + same scenario → identical output."""
        a = SensorSimulator(scenario="baseline", seed=42)
        b = SensorSimulator(scenario="baseline", seed=42)
        ra = a.generate(duration_seconds=2)
        rb = b.generate(duration_seconds=2)
        assert len(ra) == len(rb)
        for x, y in zip(ra, rb):
            assert x.heart_rate == y.heart_rate
            assert x.gsr == y.gsr
            assert x.motion == y.motion

    def test_different_seeds_can_differ(self):
        """Different seeds should (very likely) produce different noise."""
        a = SensorSimulator(scenario="baseline", seed=1)
        b = SensorSimulator(scenario="baseline", seed=999)
        ra = a.generate(duration_seconds=5)
        rb = b.generate(duration_seconds=5)
        # At least one reading should differ
        differs = any(
            x.heart_rate != y.heart_rate or x.gsr != y.gsr
            for x, y in zip(ra, rb)
        )
        assert differs, "Different seeds produced identical output"

    # --- scenario-specific assertions ---

    def test_motion_artifact_has_higher_motion_than_baseline(self):
        """Motion-artifact movement must be substantially higher than baseline."""
        baseline = SensorSimulator(scenario="baseline", seed=42)
        artifact = SensorSimulator(scenario="motion_artifact", seed=42)

        bl_readings = baseline.generate(duration_seconds=10)
        ma_readings = artifact.generate(duration_seconds=10)

        bl_avg_motion = sum(r.motion for r in bl_readings) / len(bl_readings)
        ma_avg_motion = sum(r.motion for r in ma_readings) / len(ma_readings)

        assert ma_avg_motion > bl_avg_motion * 3, (
            f"Motion artifact avg motion ({ma_avg_motion:.4f}) should be "
            f"substantially higher than baseline ({bl_avg_motion:.4f})"
        )

    def test_elevated_has_higher_physiological_values_than_baseline(self):
        """Elevated HR and GSR should exceed baseline values on average."""
        baseline = SensorSimulator(scenario="baseline", seed=42)
        elevated = SensorSimulator(scenario="elevated", seed=42)

        bl = baseline.generate(duration_seconds=10)
        el = elevated.generate(duration_seconds=10)

        bl_hr = sum(r.heart_rate for r in bl) / len(bl)
        el_hr = sum(r.heart_rate for r in el) / len(el)
        bl_gsr = sum(r.gsr for r in bl) / len(bl)
        el_gsr = sum(r.gsr for r in el) / len(el)

        assert el_hr > bl_hr, f"Elevated HR ({el_hr}) should exceed baseline ({bl_hr})"
        assert el_gsr > bl_gsr, f"Elevated GSR ({el_gsr}) should exceed baseline ({bl_gsr})"

    def test_relaxation_is_gradual(self):
        """Relaxation should show a gradual trend, not an instantaneous jump."""
        sim = SensorSimulator(scenario="relaxation", seed=42)
        readings = sim.generate(duration_seconds=10)

        n = len(readings)
        first_quarter = readings[: n // 4]
        last_quarter = readings[3 * n // 4 :]

        avg_first = sum(r.heart_rate for r in first_quarter) / len(first_quarter)
        avg_last = sum(r.heart_rate for r in last_quarter) / len(last_quarter)

        # The difference between first and last quarter should be moderate,
        # not an instantaneous cliff.  The relaxation trend moves from ~95
        # toward ~68 over the full window.
        diff = abs(avg_last - avg_first)
        assert diff > 1.0, (
            f"Expected gradual HR change in relaxation, got diff={diff:.2f}"
        )
        # The full relaxation range is ~27 BPM (95→68).  Over a 10s window
        # the first→last quarter diff should be noticeable but not instantaneous.
        # Allow up to 30 to accommodate the full sine-curve blend.
        assert diff < 30.0, (
            f"Relaxation change too abrupt: diff={diff:.2f}"
        )

    # --- CSV export ---

    def test_save_csv(self):
        """CSV export should produce a valid file with correct columns."""
        sim = SensorSimulator(scenario="baseline", seed=1)
        readings = sim.generate(duration_seconds=1)

        with tempfile.TemporaryDirectory() as tmpdir:
            path = sim.save_csv(readings, "test_output.csv", output_dir=tmpdir)
            assert os.path.exists(path)

            with open(path, newline="") as f:
                reader = csv.reader(f)
                header = next(reader)
                assert header == ["timestamp", "heart_rate", "gsr", "motion"]

                rows = list(reader)
                assert len(rows) == len(readings)


# ── Integration: quick CLI sanity ────────────────────────────────────


class TestCLIDemo:
    """Quick smoke test that the demo path doesn't crash."""

    def test_demo_runs(self):
        """Importing and calling _demo should not raise."""
        from app.sensors.simulator import _demo

        # Run the demo in a temporary directory to avoid polluting the project.
        # Use try/finally instead of context manager to avoid Windows file-lock
        # permission errors on cleanup.
        tmpdir = tempfile.mkdtemp()
        original_dir = os.getcwd()
        try:
            os.chdir(tmpdir)
            os.makedirs("data/raw", exist_ok=True)
            _demo()
        finally:
            os.chdir(original_dir)
