"""
Tests for the ingestion CLI entry point.
"""

import os

from app.config import ESP32
from app.sensors.ingest import build_arg_parser, run_ingestion

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "esp32_sample.csv")


class TestCliParser:
    def test_defaults_come_from_config(self):
        args = build_arg_parser().parse_args([])
        assert args.source == "serial"
        assert args.baud == 115200
        assert args.output_dir == "data/raw"

    def test_default_port_is_configurable_from_config(self):
        args = build_arg_parser().parse_args([])
        assert args.port == ESP32["port"]
        assert args.port == "COM6"

    def test_file_options(self):
        args = build_arg_parser().parse_args(
            ["--source", "file", "--file", FIXTURE]
        )
        assert args.source == "file"
        assert args.path == FIXTURE


class TestRunIngestion:
    def test_run_from_file(self, tmp_path):
        args = build_arg_parser().parse_args(
            [
                "--source",
                "file",
                "--file",
                FIXTURE,
                "--output-dir",
                str(tmp_path),
                "--session-id",
                "cli-session",
                "--device",
                "ESP32-S3",
            ]
        )
        summary = run_ingestion(args)
        assert summary.session_id == "cli-session"
        assert summary.valid_rows == 4
        assert os.path.exists(summary.readings_path)
