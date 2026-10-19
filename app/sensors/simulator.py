"""
MindMitra v0.1 - Sensor Simulator
===================================
Generates synthetic sensor readings for software pipeline development.

This simulator produces test data that mimics the output of the eventual
ESP32 hardware (MAX30102 + GSR + MPU6050).  The values are NOT medically
accurate — they are controlled test signals for developing the MindMitra
processing, state-detection, and recommendation modules.

When real ESP32 hardware is available, this module will be replaced by a
sensor source that reads live data.  Downstream modules will continue to
consume the same SensorReading structure unchanged.
"""

from __future__ import annotations

import csv
import math
import os
import random
from datetime import datetime, timedelta
from typing import List, Optional

from app.config import (
    DEMO_DURATION_SECONDS,
    DEMO_PRINT_LIMIT,
    RAW_DATA_DIR,
    SCENARIO_CONFIG,
    SIMULATION,
    VALID_SCENARIOS,
)
from app.sensors.models import SensorReading


class SensorSimulator:
    """
    Generates timestamped sensor readings for a chosen scenario.

    Usage::

        sim = SensorSimulator(scenario="baseline", seed=42)
        readings = sim.generate(duration_seconds=60)
        for r in readings:
            print(r.timestamp, r.heart_rate, r.gsr, r.motion)

    The same (scenario, seed) pair always produces identical output.

    Parameters:
        scenario: One of "baseline", "normal", "elevated",
                  "relaxation", "motion_artifact".
        seed: Random seed for reproducibility.  Pass None for
              non-deterministic output.
        sampling_rate_hz: Readings per second.  Defaults to the
                          project-level SIMULATION config.
        duration_seconds: Total simulation time.  Defaults to the
                          project-level SIMULATION config.
    """

    VALID_SCENARIOS = VALID_SCENARIOS

    def __init__(
        self,
        scenario: str = "baseline",
        seed: Optional[int] = None,
        sampling_rate_hz: Optional[int] = None,
        duration_seconds: Optional[float] = None,
    ) -> None:
        if scenario not in SCENARIO_CONFIG:
            raise ValueError(
                f"Unknown scenario '{scenario}'. "
                f"Valid scenarios: {VALID_SCENARIOS}"
            )

        self.scenario = scenario
        self._seed = seed
        self._rng = random.Random(seed)

        self.sampling_rate_hz = sampling_rate_hz or SIMULATION["sampling_rate_hz"]
        self.duration_seconds = duration_seconds or SIMULATION["duration_seconds"]

        self._params = SCENARIO_CONFIG[scenario]

    # ── public interface ─────────────────────────────────────────────

    def generate(
        self, duration_seconds: Optional[float] = None
    ) -> List[SensorReading]:
        """
        Generate a list of SensorReadings for the chosen scenario.

        Args:
            duration_seconds: Override the default duration.

        Returns:
            List of SensorReading objects with sequential timestamps.
        """
        dur = duration_seconds if duration_seconds is not None else self.duration_seconds
        interval = 1.0 / self.sampling_rate_hz
        n_samples = max(1, int(dur * self.sampling_rate_hz))

        start = datetime.now()
        readings: List[SensorReading] = []

        for i in range(n_samples):
            t = start + timedelta(seconds=i * interval)
            reading = self._generate_reading(t, i, n_samples)
            readings.append(reading)

        return readings

    def generate_one(
        self, timestamp: Optional[datetime] = None, index: int = 0
    ) -> SensorReading:
        """Generate a single sensor reading.

        ``index`` advances the synthetic sample counter so time-varying
        scenarios (e.g. a walking gait) keep their phase continuous between
        calls, which a live/streaming feed needs.
        """
        if timestamp is None:
            timestamp = datetime.now()
        return self._generate_reading(timestamp, index, 1)

    # ── CSV export ───────────────────────────────────────────────────

    def save_csv(
        self,
        readings: List[SensorReading],
        filename: str,
        output_dir: str = RAW_DATA_DIR,
    ) -> str:
        """
        Save readings to a CSV file.

        Args:
            readings: List of SensorReading objects.
            filename: Output filename (e.g. "baseline_demo.csv").
            output_dir: Directory to write into.

        Returns:
            The full path of the written file.
        """
        os.makedirs(output_dir, exist_ok=True)
        path = os.path.join(output_dir, filename)

        with open(path, "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["timestamp", "heart_rate", "gsr", "motion"])
            for r in readings:
                writer.writerow([
                    r.timestamp.isoformat(),
                    f"{r.heart_rate:.2f}",
                    f"{r.gsr:.4f}",
                    f"{r.motion:.4f}",
                ])

        return path

    # ── private helpers ──────────────────────────────────────────────

    def _generate_reading(
        self, t: datetime, index: int, total: int
    ) -> SensorReading:
        """
        Produce one reading by combining the scenario's base values
        with controlled noise and (where applicable) time-varying
        trends.
        """
        p = self._params
        frac = index / max(total - 1, 1)  # 0..1 progress through the window

        # ── heart rate ───────────────────────────────────────────────
        hr = self._vary(p["hr_mean"], p["hr_noise_std"])
        if self.scenario == "relaxation":
            # Gradual decrease from elevated toward resting
            hr = self._relaxation_trend(p["hr_mean"], hr, frac, high=95.0)
        if self.scenario == "motion_artifact":
            hr += self._spike(magnitude=12.0, chance=0.08)

        # ── GSR ──────────────────────────────────────────────────────
        gsr = self._vary(p["gsr_mean"], p["gsr_noise_std"])
        if self.scenario == "relaxation":
            gsr = self._relaxation_trend(p["gsr_mean"], gsr, frac, high=8.5)
        if self.scenario == "motion_artifact":
            gsr += self._spike(magnitude=2.0, chance=0.10)

        # ── motion ───────────────────────────────────────────────────
        if self.scenario == "walking":
            # Step-like gait: a smooth oscillation between 0 and ~2x
            # amplitude so accelerometer magnitude rises and falls once per
            # step (~1.6 steps/s).  Adding a little noise keeps it believable.
            gait_hz = 1.6
            amplitude = 1.2
            t_sec = index / max(self.sampling_rate_hz, 1)
            wave = 0.5 * (1.0 + math.sin(2.0 * math.pi * gait_hz * t_sec))
            motion = max(0.0, amplitude * wave + self._vary(0.0, 0.05))
        else:
            motion = self._vary(p["motion_mean"], p["motion_noise_std"])
            motion = max(0.0, motion)  # motion is a magnitude

            if self.scenario == "typing":
                # Brief hand/wrist bursts (~0.6 s every ~3.5 s) over a quiet
                # baseline: typing/gesturing while seated.  Too short and too
                # infrequent to fill a movement window (docs/MOVEMENT_SESSION.md).
                t_sec = index / max(self.sampling_rate_hz, 1)
                burst_period, burst_length, burst_level = 3.5, 0.6, 0.20
                if (t_sec % burst_period) < burst_length:
                    motion = max(motion, burst_level + self._vary(0.0, 0.05))

            if self.scenario == "motion_artifact":
                # Frequent large bursts
                motion += self._spike(magnitude=1.5, chance=0.25)
                motion = max(0.0, motion)

        return SensorReading(
            timestamp=t,
            heart_rate=round(hr, 2),
            gsr=round(gsr, 4),
            motion=round(motion, 4),
        )

    def _vary(self, mean: float, std: float) -> float:
        """Add Gaussian noise around a mean value."""
        return mean + self._rng.gauss(0, std)

    def _spike(self, magnitude: float, chance: float) -> float:
        """Occasionally add a sudden spike (used for motion artifacts)."""
        if self._rng.random() < chance:
            return self._rng.uniform(-magnitude, magnitude)
        return 0.0

    @staticmethod
    def _relaxation_trend(
        base: float, noisy: float, frac: float, high: float
    ) -> float:
        """
        Blend from an elevated value toward the base value over time.

        At frac=0 the value is close to `high`; at frac=1 it settles
        near `base`.  The blend is smooth (sine curve).
        """
        blend = 0.5 * (1.0 - math.cos(math.pi * frac))  # 0 → 1
        target = high + (base - high) * blend
        # Preserve the noise offset around the moving target
        offset = noisy - base
        return target + offset * 0.5


# ── CLI demo ─────────────────────────────────────────────────────────


def _print_table(readings: List[SensorReading], limit: int = DEMO_PRINT_LIMIT) -> None:
    """Pretty-print a small table of readings to stdout."""
    header = f"{'timestamp':<28}{'heart_rate':>12}{'gsr':>10}{'motion':>10}"
    print(header)
    print("-" * len(header))
    for r in readings[:limit]:
        print(
            f"{r.timestamp.isoformat():<28}"
            f"{r.heart_rate:>12.2f}"
            f"{r.gsr:>10.4f}"
            f"{r.motion:>10.4f}"
        )
    if len(readings) > limit:
        print(f"  ... ({len(readings) - limit} more readings omitted)")


def _demo() -> None:
    """Run a short CLI demo of the sensor simulator."""
    print("=" * 56)
    print("  MindMitra Sensor Simulator")
    print("=" * 56)
    print()

    scenarios_to_show = ["baseline", "elevated", "motion_artifact"]

    for scenario in scenarios_to_show:
        sim = SensorSimulator(scenario=scenario, seed=42,
                              duration_seconds=DEMO_DURATION_SECONDS)
        readings = sim.generate()
        print(f"Scenario: {scenario.upper()}")
        print(f"  Samples generated: {len(readings)}")
        print()
        _print_table(readings, limit=8)
        print()

        # Also save CSV
        fname = f"{scenario}_demo.csv"
        path = sim.save_csv(readings, fname)
        print(f"  CSV saved -> {path}")
        print()


if __name__ == "__main__":
    _demo()
