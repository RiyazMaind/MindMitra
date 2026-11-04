"""Delete raw pilot files that belong to a student, and nothing else.

Only regular files whose resolved parent is the raw-data directory are
removed. A stored path outside that directory is left untouched, and a
session id is never allowed to climb out of the directory.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterable, Sequence


def _safe_session_id(session_id: str) -> bool:
    if not session_id or session_id in (".", ".."):
        return False
    return "/" not in session_id and "\\" not in session_id


def unlink_pilot_files(
    session_ids: Sequence[str],
    stored_paths: Iterable[str],
    *,
    raw_root: Path,
) -> None:
    """Remove this student's conventional raw files inside ``raw_root``."""
    root = raw_root.resolve()
    targets: list[Path] = []
    for session_id in session_ids:
        if not _safe_session_id(session_id):
            continue
        targets.append(root / f"{session_id}.csv")
        targets.append(root / f"{session_id}.errors.csv")
        targets.append(root / f"{session_id}.manifest.json")
    for stored in stored_paths:
        path = Path(stored)
        if path.is_absolute():
            targets.append(path)
        elif path.name and path.name not in (".", ".."):
            targets.append(root / path.name)

    seen: set[Path] = set()
    for target in targets:
        try:
            resolved = target.resolve()
        except OSError:
            continue
        if resolved in seen or resolved.parent != root or not resolved.is_file():
            continue
        seen.add(resolved)
        resolved.unlink()
