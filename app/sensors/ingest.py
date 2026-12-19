"""
MindMitra - Ingestion CLI
==========================
Command-line entry point for collecting raw ESP32 sensor data.

Examples::

    # Live collection from an ESP32 on COM6 for up to 3 minutes
    python -m app.sensors.ingest --source serial --port COM6 --duration 180

    # Replay a recorded file (no hardware required)
    python -m app.sensors.ingest --source file --file tests/fixtures/esp32_sample.csv

Raw readings and rejected-line diagnostics are written to the configured
output directory (default ``data/raw``).
"""

from __future__ import annotations

import argparse
from typing import Optional, Sequence

from app.config import ESP32, INGESTION
from app.sensors.collector import IngestionCollector, SessionSummary, new_session_id
from app.sensors.sources import BleSource, FileSource, ReadingSource, SerialSource
from app.sensors.storage import RawCsvStore


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.sensors.ingest",
        description="Collect raw ESP32 sensor CSV data into local files.",
    )
    parser.add_argument(
        "--source",
        choices=["serial", "ble", "file"],
        default="serial",
        help="Where to read from (default: serial).",
    )
    parser.add_argument(
        "--port", default=ESP32["port"], help="Serial port, e.g. COM6."
    )
    parser.add_argument(
        "--baud", type=int, default=ESP32["baud_rate"], help="Serial baud rate."
    )
    parser.add_argument(
        "--file", dest="path", default=None, help="Input file when --source file."
    )
    parser.add_argument(
        "--output-dir",
        default=INGESTION["output_dir"],
        help="Directory for raw CSV output.",
    )
    parser.add_argument(
        "--session-id", default=None, help="Session id (default: generated)."
    )
    parser.add_argument(
        "--firmware", default=INGESTION["firmware_version"], help="Firmware version."
    )
    parser.add_argument(
        "--device", default=INGESTION["device"], help="Device identifier."
    )
    parser.add_argument(
        "--max-valid",
        type=int,
        default=INGESTION["max_valid"],
        help="Stop after this many accepted rows.",
    )
    parser.add_argument(
        "--duration",
        type=float,
        default=INGESTION["duration_seconds"],
        help="Stop after this many seconds.",
    )
    return parser


def _build_source(args: argparse.Namespace) -> ReadingSource:
    if args.source == "file":
        if not args.path:
            raise SystemExit("--file is required when --source file")
        return FileSource(args.path)
    if args.source == "ble":
        return BleSource(timeout=ESP32["timeout"])
    return SerialSource(args.port, baud_rate=args.baud, timeout=ESP32["timeout"])


def run_ingestion(args: argparse.Namespace) -> SessionSummary:
    """Build the source/store/collector and run one collection."""
    source = _build_source(args)
    session_id = args.session_id or new_session_id()
    store = RawCsvStore(args.output_dir, session_id=session_id)
    collector = IngestionCollector(
        source,
        store,
        session_id=session_id,
        firmware_version=args.firmware,
        device=args.device,
        max_valid=args.max_valid,
        duration_seconds=args.duration,
    )
    return collector.run()


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_arg_parser().parse_args(argv)
    print(f"Collecting from {args.source} into {args.output_dir} ...")
    try:
        summary = run_ingestion(args)
    except KeyboardInterrupt:
        print("\nCollection interrupted.")
        return 130

    print("=" * 48)
    print(f"Session        : {summary.session_id}")
    print(f"Total lines    : {summary.total_lines}")
    print(f"Valid rows     : {summary.valid_rows}")
    print(f"Skipped lines  : {summary.skipped_lines}")
    print(f"Header lines   : {summary.header_lines}")
    print(f"Wrong-field    : {summary.wrong_field_count}")
    print(f"Malformed      : {summary.malformed_rows}")
    print(f"Readings CSV   : {summary.readings_path}")
    print(f"Diagnostics CSV: {summary.errors_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
