"""Generate the synthetic Model 2 interaction dataset.

Model 2 (activity helpfulness predictor) needs training data of the
form ``(state, need, activity, outcome)``.  No real interaction log
exists yet, so this generator *simulates* the closed loop: students
with persistent sensor-pattern states, self-selected needs, activity
choices, and outcomes drawn from a documented **hidden ground truth**.

Two CSVs are written to ``model_training/data`` (see the manifest
``README_interactions.md`` written next to them):

* ``mindmitra_activity_interactions.csv`` — the **logged** feedback:
  one row per simulated session with only the chosen activity's
  outcome, exactly what the app's SQLite schema would record.
* ``mindmitra_activity_interactions_fullinfo.csv`` — **full
  information**: every fitting candidate's outcome per session.  It
  exists ONLY for offline policy evaluation against baselines (a
  simulator can compute counterfactuals; a real log never could).

Hidden ground truth (what Model 2 must discover, documented here so the
experiment is falsifiable):

    latent_helpfulness = clip01(
        BASE_HELPFULNESS
        + STATE_CATEGORY_BONUS[category][state]   # state x activity interaction
        + student_affinity[student][activity]     # personal preference
        + N(0, OUTCOME_NOISE)                     # irreducible noise
    )

    subjective_rating  = clip01(latent + N(0, RATING_NOISE))
    subjective_helped  = rating >= 0.5
    completed         ~ Bernoulli(0.55 + 0.4 * latent)
    physiological     = clip01(latent + N(0, 0.15)) when completed,
                        reliable ~ Bernoulli(0.75), else missing

Student states follow a sticky per-student Markov chain (0.75 stay
probability), needs are drawn conditional on the state, and activities
are chosen by a softmax policy over affinity + running average of past
outcomes + exploration noise — so history genuinely helps, which is
exactly what Model 2's history features exploit.

**Everything here is synthetic.**  These files validate the pipeline
and the offline evaluation only; their metrics are NOT real-world
effectiveness claims, and the states are sensor-pattern categories,
not diagnoses (same limitation as Model 1; see roadmap Phase 9).

Run from the repository root or model_training/:

    python model_training/generate_interactions_dataset.py
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path
from typing import Dict, Tuple

import numpy as np
import pandas as pd

# Make ``app.*`` importable no matter where this script is started from.
_PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from app.activities import default_catalog  # noqa: E402
from app.config import MODEL2, NEEDS  # noqa: E402

# ── paths & output contract ─────────────────────────────────────────

DATA_DIR = _PROJECT_ROOT / "model_training" / "data"
LOGGED_FILENAME = "mindmitra_activity_interactions.csv"
FULLINFO_FILENAME = "mindmitra_activity_interactions_fullinfo.csv"
MANIFEST_FILENAME = "README_interactions.md"
LOGGED_PATH = DATA_DIR / LOGGED_FILENAME
FULLINFO_PATH = DATA_DIR / FULLINFO_FILENAME
MANIFEST_PATH = DATA_DIR / MANIFEST_FILENAME

EXPECTED_COLUMNS = [
    "student_id", "session_index", "state", "need",
    "available_time_seconds", "activity_id", "completed",
    "subjective_helped", "subjective_rating", "subjective_score",
    "physiological_score", "physiological_reliable",
]

FULLINFO_EXPECTED_COLUMNS = [
    "student_id", "session_index", "state", "need",
    "available_time_seconds", "activity_id", "subjective_score",
    "latent_helpfulness",
]

# ── simulation parameters ───────────────────────────────────────────

SEED = 42
N_STUDENTS = 60
SESSIONS_PER_STUDENT = 24

STATE_LABELS = tuple(MODEL2["state_labels"])
NEED_LABELS = tuple(NEEDS)

TIME_CHOICES_S = (120, 180, 300, 600, 900)
TIME_PROBS = (0.20, 0.25, 0.30, 0.15, 0.10)

STATE_STAY_PROB = 0.75          # states are sticky within a student

BASE_HELPFULNESS = 0.55
OUTCOME_NOISE = 0.10
RATING_NOISE = 0.08

# How strongly each activity category suits each sensor-pattern state.
STATE_CATEGORY_BONUS: Dict[str, Dict[str, float]] = {
    "breathing":  {"NORMAL": 0.00, "MEDIUM": 0.15, "NOT_NORMAL": -0.05},
    "meditation": {"NORMAL": 0.02, "MEDIUM": 0.12, "NOT_NORMAL": -0.05},
    "stretching": {"NORMAL": -0.05, "MEDIUM": 0.00, "NOT_NORMAL": 0.15},
    "yoga":       {"NORMAL": -0.03, "MEDIUM": 0.02, "NOT_NORMAL": 0.12},
    "movement":   {"NORMAL": -0.05, "MEDIUM": 0.00, "NOT_NORMAL": 0.15},
    "break":      {"NORMAL": 0.00, "MEDIUM": 0.05, "NOT_NORMAL": 0.10},
    "hydration":  {"NORMAL": 0.02, "MEDIUM": 0.05, "NOT_NORMAL": 0.08},
}

# Needs drawn conditional on the current state (the student's state
# nudges which need they select; it never determines it).
STATE_NEED_WEIGHTS: Dict[str, Dict[str, float]] = {
    "NORMAL":     {"relaxation": 0.15, "focus": 0.35, "restless": 0.10,
                   "tiredness": 0.20, "break": 0.20},
    "MEDIUM":     {"relaxation": 0.35, "focus": 0.15, "restless": 0.20,
                   "tiredness": 0.10, "break": 0.20},
    "NOT_NORMAL": {"relaxation": 0.30, "focus": 0.05, "restless": 0.25,
                   "tiredness": 0.15, "break": 0.25},
}

AFFINITY_SIGMA = 0.20           # per-student preference spread
POLICY_EXPLORATION = 0.60       # softmax exploration noise scale
POLICY_HISTORY_WEIGHT = 0.35    # weight of running avg past helpfulness
POLICY_AFFINITY_WEIGHT = 1.00


def _catalog():
    return default_catalog()


def _candidates(need: str, available_time_seconds: int):
    """Activities that suit the need and fit the time (the app's filter)."""
    return _catalog().for_need(need, available_time_seconds=available_time_seconds)


def _latent_helpfulness(category: str, state: str, affinity: float,
                        noise: float) -> float:
    bonus = STATE_CATEGORY_BONUS.get(category, {}).get(state, 0.0)
    return float(np.clip(BASE_HELPFULNESS + bonus + affinity + noise, 0.0, 1.0))


def build(
    *,
    seed: int = SEED,
    n_students: int = N_STUDENTS,
    sessions_per_student: int = SESSIONS_PER_STUDENT,
) -> Tuple[pd.DataFrame, pd.DataFrame, dict]:
    """Simulate the closed loop; returns (logged, fullinfo, meta)."""
    rng = np.random.default_rng(seed)
    catalog = _catalog()
    categories = {a.activity_id: a.category
                  for a in catalog.list(active_only=False)}
    activity_ids = sorted(categories)

    logged_rows = []
    fullinfo_rows = []

    for s in range(n_students):
        student_id = f"sim-student-{s:03d}"
        affinity = {
            a: float(rng.normal(0.0, AFFINITY_SIGMA)) for a in activity_ids
        }
        state_base = rng.dirichlet(np.full(len(STATE_LABELS), 2.0))
        state = str(rng.choice(STATE_LABELS, p=state_base))
        running_avg: Dict[str, float] = {}  # this student's past outcomes

        for session_index in range(1, sessions_per_student + 1):
            # ── state: sticky per-student Markov chain ──────────────
            if rng.random() > STATE_STAY_PROB:
                state = str(rng.choice(STATE_LABELS, p=state_base))

            # ── need: self-selected, nudged by state ────────────────
            weights = STATE_NEED_WEIGHTS[state]
            need = str(rng.choice(NEED_LABELS,
                                  p=[weights[n] for n in NEED_LABELS]))

            available_time = int(rng.choice(TIME_CHOICES_S, p=TIME_PROBS))

            candidates = _candidates(need, available_time)
            if not candidates:
                continue

            # ── outcomes for every fitting candidate (full info) ────
            outcomes = {}
            for activity in candidates:
                latent = _latent_helpfulness(
                    categories[activity.activity_id], state,
                    affinity[activity.activity_id],
                    float(rng.normal(0.0, OUTCOME_NOISE)),
                )
                rating = float(np.clip(
                    latent + float(rng.normal(0.0, RATING_NOISE)), 0.0, 1.0
                ))
                outcomes[activity.activity_id] = (latent, rating)
                fullinfo_rows.append({
                    "student_id": student_id,
                    "session_index": session_index,
                    "state": state,
                    "need": need,
                    "available_time_seconds": available_time,
                    "activity_id": activity.activity_id,
                    "subjective_score": round(rating, 6),
                    "latent_helpfulness": round(latent, 6),
                })

            # ── choice: affinity + personal history + exploration ───
            scores = []
            for activity in candidates:
                aid = activity.activity_id
                history = running_avg.get(aid, 0.5)
                scores.append(
                    POLICY_AFFINITY_WEIGHT * affinity[aid]
                    + POLICY_HISTORY_WEIGHT * (history - 0.5)
                    + float(rng.gumbel(0.0, POLICY_EXPLORATION))
                )
            probs = np.exp(scores - np.max(scores))
            probs = probs / probs.sum()
            chosen = candidates[int(rng.choice(len(candidates), p=probs))]

            latent, rating = outcomes[chosen.activity_id]
            completed = int(rng.random() < (0.55 + 0.4 * latent))
            helped = int(rating >= 0.5)

            if completed:
                physiological = float(np.clip(
                    latent + float(rng.normal(0.0, 0.15)), 0.0, 1.0
                ))
                reliable = int(rng.random() < 0.75)
            else:
                physiological = None
                reliable = 0

            logged_rows.append({
                "student_id": student_id,
                "session_index": session_index,
                "state": state,
                "need": need,
                "available_time_seconds": available_time,
                "activity_id": chosen.activity_id,
                "completed": completed,
                "subjective_helped": helped,
                "subjective_rating": round(rating, 6),
                "subjective_score": round(rating, 6),
                "physiological_score": (
                    None if physiological is None else round(physiological, 6)
                ),
                "physiological_reliable": (
                    None if not completed else reliable
                ),
            })

            # update this student's personal history (what helped them)
            prev = running_avg.get(chosen.activity_id)
            running_avg[chosen.activity_id] = (
                rating if prev is None else 0.7 * prev + 0.3 * rating
            )

    logged = pd.DataFrame(logged_rows, columns=EXPECTED_COLUMNS)
    fullinfo = pd.DataFrame(fullinfo_rows, columns=FULLINFO_EXPECTED_COLUMNS)
    meta = {
        "seed": seed,
        "n_students": n_students,
        "sessions_per_student": sessions_per_student,
        "logged_rows": len(logged),
        "fullinfo_rows": len(fullinfo),
        "generator": Path(__file__).name,
        "synthetic": True,
    }
    return logged, fullinfo, meta


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(
    directory: Path = DATA_DIR,
    *,
    seed: int = SEED,
    n_students: int = N_STUDENTS,
    sessions_per_student: int = SESSIONS_PER_STUDENT,
) -> dict:
    """Build and write both CSVs plus the manifest; returns provenance."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    logged, fullinfo, meta = build(
        seed=seed, n_students=n_students,
        sessions_per_student=sessions_per_student,
    )
    logged_path = directory / LOGGED_FILENAME
    fullinfo_path = directory / FULLINFO_FILENAME
    logged.to_csv(logged_path, index=False, float_format="%.6f",
                  lineterminator="\n")
    fullinfo.to_csv(fullinfo_path, index=False, float_format="%.6f",
                    lineterminator="\n")

    state_share = logged["state"].value_counts(normalize=True).round(4)
    need_share = logged["need"].value_counts(normalize=True).round(4)
    text = f"""# Synthetic Model 2 interaction dataset (SYNTHETIC)

> **SYNTHETIC DATA.** Every row is simulated by
> `{meta['generator']}` from the documented **ground truth** in that
> script (state-category benefit table + per-student affinities +
> noise).  These files validate the Model 2 training pipeline and the
> offline policy evaluation ONLY.  They are not recordings of real
> people, and metrics computed on them are not real-world
> effectiveness claims.  Replace with logged app sessions (see
> docs/DATA_MODEL.md) before any deployment claim.

## Files

| File | Rows | Meaning |
|---|---|---|
| `{LOGGED_FILENAME}` | {meta['logged_rows']} | Logged feedback: one row per simulated session (chosen activity only) |
| `{FULLINFO_FILENAME}` | {meta['fullinfo_rows']} | Full information: every fitting candidate's outcome per session, for offline evaluation only |

## Provenance

- generator: `{meta['generator']}`
- seed: {meta['seed']}
- students: {meta['n_students']} x {meta['sessions_per_student']} sessions
- logged sha256: `{_sha256(logged_path)}`
- fullinfo sha256: `{_sha256(fullinfo_path)}`

## Simulated distributions (logged file)

- state share: {state_share.to_dict()}
- need share: {need_share.to_dict()}
- mean subjective score: {logged['subjective_score'].mean():.4f}
- completion rate: {logged['completed'].mean():.4f}

## Ground truth (summary)

`latent = clip01(0.55 + category_state_bonus + student_affinity + noise)`;
see the module docstring of `{meta['generator']}` for the exact rule.
"""
    manifest_path = directory / MANIFEST_FILENAME
    manifest_path.write_text(text, encoding="utf-8")

    return {
        **meta,
        "logged_sha256": _sha256(logged_path),
        "fullinfo_sha256": _sha256(fullinfo_path),
        "logged_path": str(logged_path),
        "fullinfo_path": str(fullinfo_path),
        "manifest_path": str(manifest_path),
        "text": text,
    }


if __name__ == "__main__":
    provenance = write()
    print(f"wrote {provenance['logged_rows']} logged rows -> "
          f"{provenance['logged_path']}")
    print(f"wrote {provenance['fullinfo_rows']} full-info rows -> "
          f"{provenance['fullinfo_path']}")
    print(f"manifest -> {provenance['manifest_path']}")
