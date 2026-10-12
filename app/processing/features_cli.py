"""
MindMitra - Windowed Feature Extraction CLI
===========================================
Command-line entry point for Phase 3 feature extraction on a stored raw
session CSV.

Example::

    python -m app.processing.features_cli --input data/raw/<session>.csv \\
        --window-size 50

Writes ``<input>.features.csv`` next to the raw file.  The raw file itself
is never modified.
"""

from __future__ import annotations

import argparse
import os
from typing import Optional, Sequence

from app.processing.features import run_features_on_csv


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.processing.features_cli",
        description="Extract windowed features from a stored raw session CSV.",
    )
    parser.add_argument("--input", required=True, help="Raw session CSV path.")
    parser.add_argument(
        "--output",
        default=None,
        help="Feature report CSV path (default: '<input>.features.csv').",
    )
    parser.add_argument(
        "--window-size",
        type=int,
        default=None,
        help="Samples per feature window (default: config FEATURES.window_size).",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if not os.path.exists(args.input):
        parser.error(f"input file not found: {args.input}")
    if args.window_size is not None and args.window_size < 1:
        parser.error("--window-size must be >= 1")
    output = args.output or f"{args.input}.features.csv"

    windows = run_features_on_csv(
        args.input, output, window_size=args.window_size
    )

    print(f"Windows extracted    : {len(windows)}")
    for window in windows:
        hr = window.heart_rate
        moving = "yes" if window.accel.movement_detected.value == 1.0 else "no"
        hr_flag = "" if hr.median_bpm.available else " (hr unavailable)"
        print(
            f"Window {window.meta.window_index}: "
            f"[{window.meta.start_time_ms}, {window.meta.end_time_ms}] "
            f"n={window.meta.n_total} moving={moving}{hr_flag}"
        )
    print(f"Feature report CSV   : {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
