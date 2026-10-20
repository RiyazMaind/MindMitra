"""Generate the interleaved-session training dataset (MindMitra Model 1, Phase 4).

Why this exists
---------------
The original synthetic CSV writes its labels as three contiguous time blocks
(rows 0-1999 NORMAL, 2000-3999 MEDIUM, 4000-5999 NOT_NORMAL), so a chronological
70/15/15 split leaves validation and test containing only NOT_NORMAL. That was
documented in Phase 2 and decided in the roadmap's Phase 4 note.

This script re-lays the **same 6,000 rows** into 60 interleaved sessions of
100 rows so that:

* a chronological 70/15/15 split contains all three classes in every split,
* no session straddles a split boundary (adjacent, near-identical rows cannot
  leak from training into evaluation),
* the structure resembles real multi-session recordings planned for Phase 9.

Nothing about the sensor values is changed: same rows, same values, same
column order. Only the recording order (``time_ms``) and session membership
differ. The original CSV is never modified.

Usage
-----
    python model_training/generate_interleaved_dataset.py

Outputs
-------
    data/mindmitra_sensor_interleaved_sessions.csv
    data/README_interleaved_sessions.md   (provenance manifest)

This dataset remains **synthetic**: labels are generated scenario tags, not
validated human states, and results from it must not be presented as
real-world accuracy.
"""

from __future__ import annotations

import argparse
import hashlib
import random
import sys
from datetime import date
from pathlib import Path

import pandas as pd

try:
    import config
except ImportError:  # imported from another working directory
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import config

SOURCE_PATH = config.DATASET_PATH
OUTPUT_PATH = config.INTERLEAVED_DATASET_PATH
MANIFEST_PATH = config.INTERLEAVED_MANIFEST_PATH

EXPECTED_COLUMNS = config.EXPECTED_COLUMNS
CLASS_LABELS = config.CLASS_LABELS
TIMESTAMP = config.TIMESTAMP_COLUMN
TARGET = config.TARGET_COLUMN
SESSION_LENGTH = config.SESSION_LENGTH
SPLIT_FRACTIONS = config.SPLIT_FRACTIONS
SEED = config.GENERATOR_SEED
STEP_MS = 1000

SEGMENT_ORDER = ("train", "validation", "test")


# ── Helpers ──────────────────────────────────────────────────────────


def sha256_of(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _row_multiset(frame: pd.DataFrame) -> list[tuple]:
    """All rows as comparable tuples, ignoring the timestamp column."""
    cols = [c for c in EXPECTED_COLUMNS if c != TIMESTAMP]
    return sorted(frame[cols].itertuples(index=False, name=None))


def _arrange(
    records: list[tuple],
    rng: random.Random,
    forbidden_first: str | None = None,
) -> list[tuple]:
    """Order sessions so no two adjacent sessions share a label.

    Uses the standard largest-remaining-count greedy (always valid here because
    no label dominates: 14 of 42 sessions), with seeded tie-breaking so the
    layout is varied but reproducible. ``forbidden_first`` keeps a split
    boundary from putting two sessions of the same class next to each other
    across segments.

    Chunks are re-attached per label in their original chronological order, so
    a class's sessions still read as consecutive pieces of its source block.
    """
    labels = [label for label, _ in records]
    queues: dict[str, list] = {}
    for label, chunk in records:
        queues.setdefault(label, []).append(chunk)
    counts = {label: labels.count(label) for label in queues}

    sequence: list[str] = []
    previous = forbidden_first
    while sum(counts.values()):
        eligible = [l for l, c in counts.items() if c > 0 and l != previous]
        if not eligible:
            raise ValueError(
                f"No legal session order with previous label {previous!r} and counts {counts}"
            )
        top_count = max(counts[l] for l in eligible)
        top = [l for l in eligible if counts[l] == top_count]
        rng.shuffle(top)
        pick = top[0]
        sequence.append(pick)
        counts[pick] -= 1
        previous = pick

    clashes = sum(a == b for a, b in zip(sequence, sequence[1:]))
    if clashes:
        raise AssertionError(f"session order still has {clashes} same-label adjacencies")

    return [(label, queues[label].pop(0)) for label in sequence]


def split_boundaries(n_rows: int) -> tuple[int, int]:
    train_end = int(n_rows * SPLIT_FRACTIONS["train"])
    val_end = train_end + int(n_rows * SPLIT_FRACTIONS["validation"])
    return train_end, val_end


# ── Core build ───────────────────────────────────────────────────────


def build(
    source_path: Path = SOURCE_PATH,
    seed: int = SEED,
    session_length: int = SESSION_LENGTH,
) -> tuple[pd.DataFrame, dict]:
    """Build the interleaved dataset in memory. Returns (frame, report)."""
    source_path = Path(source_path)
    src = pd.read_csv(source_path)
    if list(src.columns) != EXPECTED_COLUMNS:
        raise ValueError(
            f"Source columns {list(src.columns)} do not match contract {EXPECTED_COLUMNS}"
        )

    n_rows = len(src)
    train_end, val_end = split_boundaries(n_rows)
    for name, boundary in (("train", train_end), ("validation", val_end), ("test", n_rows)):
        if boundary % session_length:
            raise ValueError(
                f"The {name} split boundary at row {boundary} falls inside a "
                f"{session_length}-row session; adjust SESSION_LENGTH or the split fractions."
            )

    # 1) Chunk each class's rows into consecutive sessions (original order kept).
    sessions: dict[str, list[pd.DataFrame]] = {}
    for label in CLASS_LABELS:
        rows = src[src[TARGET] == label].sort_values(TIMESTAMP)
        if len(rows) % session_length:
            raise ValueError(
                f"{len(rows)} rows for class {label} is not divisible by session_length={session_length}"
            )
        sessions[label] = [
            rows.iloc[i : i + session_length].reset_index(drop=True)
            for i in range(0, len(rows), session_length)
        ]

    # 2) Allocate sessions to split segments, evenly across classes.
    segment_sessions = {
        "train": train_end // session_length,
        "validation": (val_end - train_end) // session_length,
        "test": (n_rows - val_end) // session_length,
    }
    per_class = {}
    for segment, count in segment_sessions.items():
        if count % len(CLASS_LABELS):
            raise ValueError(
                f"{segment} gets {count} sessions, not divisible by {len(CLASS_LABELS)} classes"
            )
        per_class[segment] = count // len(CLASS_LABELS)

    rng = random.Random(seed)
    cursors = {label: 0 for label in CLASS_LABELS}
    planned: dict[str, list[tuple]] = {}
    previous_segment_last: str | None = None
    for segment in SEGMENT_ORDER:
        records: list[tuple] = []
        for label in CLASS_LABELS:
            start = cursors[label]
            stop = start + per_class[segment]
            records.extend((label, chunk) for chunk in sessions[label][start:stop])
            cursors[label] = stop
        planned[segment] = _arrange(records, rng, forbidden_first=previous_segment_last)
        previous_segment_last = planned[segment][-1][0]

    for label in CLASS_LABELS:
        if cursors[label] != len(sessions[label]):
            raise AssertionError(f"Session allocation for {label} did not consume every session")

    # 3) Concatenate and assign a fresh, strictly 1 Hz timeline.
    ordered = [chunk for segment in SEGMENT_ORDER for _, chunk in planned[segment]]
    out = pd.concat(ordered, ignore_index=True)
    out[TIMESTAMP] = src[TIMESTAMP].min() + pd.RangeIndex(len(out)) * STEP_MS
    out = out[EXPECTED_COLUMNS]

    # Count adjacent sessions sharing a label across the whole file (seams included).
    all_session_labels = [
        label for segment in SEGMENT_ORDER for label, _ in planned[segment]
    ]
    adjacent_clashes = sum(
        a == b for a, b in zip(all_session_labels, all_session_labels[1:])
    )

    report = {
        "source": source_path.name,
        "source_sha256": sha256_of(source_path),
        "output": Path(OUTPUT_PATH).name,
        "seed": seed,
        "session_length": session_length,
        "rows": len(out),
        "sessions": {segment: planned_count for segment, planned_count in segment_sessions.items()},
        "segments": {},
        "label_blocks": int((out[TARGET] != out[TARGET].shift()).sum()),
        "adjacent_same_label_sessions": adjacent_clashes,
        "generated_on": date.today().isoformat(),
    }
    for segment in SEGMENT_ORDER:
        counts = planned[segment]
        report["segments"][segment] = {
            "sessions": len(counts),
            "rows": len(counts) * session_length,
            "sessions_per_class": per_class[segment],
            "rows_per_class": per_class[segment] * session_length,
        }

    _validate(src, out, session_length)
    return out, report


# ── Validation ───────────────────────────────────────────────────────


def _validate(src: pd.DataFrame, out: pd.DataFrame, session_length: int) -> None:
    """Fail loudly if the generated frame breaks any design guarantee."""
    assert list(out.columns) == EXPECTED_COLUMNS, "column contract changed"
    assert len(out) == len(src), "row count changed"

    # Same rows, byte-for-byte values: only the order differs.
    assert _row_multiset(src) == _row_multiset(out), "sensor values were altered"

    # Labels untouched and balanced.
    before = src[TARGET].value_counts().to_dict()
    after = out[TARGET].value_counts().to_dict()
    assert before == after, f"label counts changed: {before} -> {after}"

    # Timeline: strictly 1 Hz, no gaps or duplicates.
    steps = out[TIMESTAMP].diff().dropna()
    assert out[TIMESTAMP].is_monotonic_increasing, "timestamps not sorted"
    assert (steps == STEP_MS).all(), "timestamps are not a uniform 1 Hz series"
    assert not out[TIMESTAMP].duplicated().any(), "duplicate timestamps"

    # Session structure: contiguous blocks of equal length.
    block_id = (out[TARGET] != out[TARGET].shift()).cumsum()
    sizes = out.groupby(block_id).size()
    assert len(sizes) == len(out) // session_length, "unexpected number of sessions"
    assert (sizes == session_length).all(), "sessions are not equal length"

    # Split guarantees: whole sessions, every class present, balanced counts.
    n = len(out)
    train_end, val_end = split_boundaries(n)
    for name, (start, stop) in {
        "train": (0, train_end),
        "validation": (train_end, val_end),
        "test": (val_end, n),
    }.items():
        counts = out.iloc[start:stop][TARGET].value_counts()
        assert set(counts.index) == set(CLASS_LABELS), f"{name} split is missing a class"
        assert counts.nunique() == 1, f"{name} split has unbalanced classes: {counts.to_dict()}"


# ── Manifest + CLI ───────────────────────────────────────────────────


def write_manifest(report: dict) -> Path:
    lines = [
        "# Interleaved-session training dataset (SYNTHETIC, derived)",
        "",
        "## File",
        f"`{report['output']}`",
        "",
        "## Why it exists",
        "The original `mindmitra_sensor_3class_synthetic.csv` writes its three labels as",
        "three contiguous time blocks, so a chronological 70/15/15 split puts only",
        "`NOT_NORMAL` in validation and test (roadmap Phase 2 finding, Phase 4 decision).",
        "This file re-lays the **same 6,000 rows** into interleaved sessions so every",
        "chronological split contains all three classes and no session straddles a split.",
        "",
        "## Provenance",
        f"- Generator: `model_training/generate_interleaved_dataset.py` (run: `python model_training/generate_interleaved_dataset.py`)",
        f"- Generated on: {report['generated_on']}",
        f"- Source: `{report['source']}` (sha256 `{report['source_sha256']}`)",
        f"- Seed: {report['seed']} · session length: {report['session_length']} rows "
        f"({report['session_length']} s at 1 Hz) · timestamp step: {STEP_MS} ms",
        "- Timestamps are a fresh timeline starting at the source's first timestamp;",
        "  sessions follow each other back-to-back, so the cadence stays a uniform 1 Hz.",
        "- Sensor values are copied unchanged: this file is a re-ordering of the source,",
        "  not a re-generation.",
        "",
        "## Layout",
        "",
        "| split | rows | sessions | rows per class | sessions per class |",
        "|---|---|---|---|---|",
    ]
    for segment in SEGMENT_ORDER:
        s = report["segments"][segment]
        lines.append(
            f"| {segment} | {s['rows']} | {s['sessions']} | {s['rows_per_class']} | {s['sessions_per_class']} |"
        )
    lines += [
        "",
        f"- Total sessions: {sum(report['sessions'].values())} "
        f"({report['sessions']})",
        f"- Label blocks in the file: {report['label_blocks']} contiguous sessions",
        f"- Adjacent sessions sharing a label: {report['adjacent_same_label_sessions']} (session order is shuffled within each split)",
        "- Columns: identical to the source (`time_ms, ir, bpm, gsr_adc, ax, ay, az, gx, gy, gz, accel_magnitude, label`)",
        "",
        "## Limitations",
        "- **Synthetic.** Every row and label comes from the original synthetic generator;",
        "  labels are scenario tags, not validated human self-reports.",
        "- All three splits come from the same generator and the same underlying rows, so",
        "  low leakage risk here says nothing about real recordings.",
        "- Perfect class balance per split is by construction, not a property of real data.",
        "- Not a diagnostic tool: these classes do not diagnose stress or any",
        "  medical/psychological condition, and no result from this file establishes",
        "  real-world accuracy.",
        "",
    ]
    MANIFEST_PATH.write_text("\n".join(lines), encoding="utf-8")
    return MANIFEST_PATH


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=int, default=SEED, help="session-order shuffle seed")
    parser.add_argument(
        "--session-length", type=int, default=SESSION_LENGTH, help="rows per session"
    )
    args = parser.parse_args(argv)

    out, report = build(seed=args.seed, session_length=args.session_length)
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(OUTPUT_PATH, index=False)
    manifest = write_manifest(report)

    print(f"Wrote {OUTPUT_PATH} ({len(out):,} rows, {sum(report['sessions'].values())} sessions)")
    print(f"Wrote {manifest}")
    print(f"Source sha256 : {report['source_sha256']}")
    print(f"Seed / session: {report['seed']} / {report['session_length']} rows")
    for segment in SEGMENT_ORDER:
        s = report["segments"][segment]
        print(
            f"  {segment:10s} {s['rows']:5,} rows | {s['sessions']:2} sessions | "
            f"{s['rows_per_class']:,} rows per class"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
