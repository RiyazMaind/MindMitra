"""
MindMitra - Data Quality CLI
=============================
Command-line entry point for running the Phase 2 quality checks on a
stored raw session CSV.

Example::

    python -m app.processing.quality_cli --input data/raw/<session>.csv

Writes ``<input>.quality.csv`` next to the raw file.  The raw file itself
is never modified.
"""

from __future__ import annotations

import argparse
import os
from typing import Optional, Sequence

from app.processing.quality import run_quality_on_csv


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.processing.quality_cli",
        description="Run sensor data-quality checks on a stored raw session CSV.",
    )
    parser.add_argument("--input", required=True, help="Raw session CSV path.")
    parser.add_argument(
        "--output",
        default=None,
        help="Quality report CSV path (default: '<input>.quality.csv').",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if not os.path.exists(args.input):
        parser.error(f"input file not found: {args.input}")
    output = args.output or f"{args.input}.quality.csv"

    quality = run_quality_on_csv(args.input, output)
    total = len(quality.readings)
    passed = sum(1 for q in quality.readings if q.passed)

    print(f"Readings assessed : {total}")
    if total:
        print(f"Passing           : {passed} ({100 * passed / total:.1f}%)")
        for w in quality.motion_windows:
            flags = "|".join(w.flags) or "-"
            print(
                f"Motion window     : [{w.start_time_ms}, {w.end_time_ms}] "
                f"passed={w.passed} flags={flags}"
            )
    print(f"Quality report CSV : {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
