# Data Model and Database

MindMitra stores structured records in SQLite (`app/database/`) while **raw sensor readings remain in the CSV files** written by `app/sensors` (`data/raw/<session_id>.csv`). The database links a session to its raw file by path and metadata rather than duplicating every reading.

Schema `app/database/schema.py`, repository/session logging `app/database/repository.py`.

## Migrations

- The schema version is tracked with SQLite's `PRAGMA user_version`.
- `MIGRATIONS` is an ordered tuple of `Migration(version, name, sql)`. Applied migrations are never re-run; `migrate()` returns the resulting version.
- Migrations are **strictly additive**: tables use `CREATE TABLE IF NOT EXISTS`, each migration runs in its own transaction, and existing data is **never dropped or reset**.
- **Migration 2 — `model2_state_context_columns` (Model 2, additive).** Adds `state_label TEXT` and `state_confidence REAL` to `sessions` (the Model 1 sensor-pattern category observed at session start — context only, never a diagnosis) and `state_label TEXT` to `recommendations` (the state context the recommendation was made under; NULL when none was used, e.g. Phase A/B recommendations). `Database.load_state_outcomes(student_id)` joins responses with their session's state and returns `app.advisor.StateOutcome` records, which feed Model 2's per-student `(activity, state)` / `(activity, need)` history features. Old rows keep NULL in the new columns; nothing is dropped or rewritten.

- To evolve the schema, append a new `Migration` with the next version. Do not edit an already-released migration.
- `connect(path)` opens a connection with foreign keys enabled; `initialize(path)` opens and migrates.

```python
from app.database import Database

with Database("data/mindmitra.db") as db:
    db.upsert_student("student-1")
    db.create_session("sess-1", student_id="student-1", need="relaxation")
```

## Tables

### `students`
- `student_id` (PK) — anonymous/pseudonymous local identifier. Avoid names or unnecessary identifying detail.
- `created_at`
- `consent_status` — `granted` or `withdrawn` for the consented pilot ([PILOT_PROTOCOL.md](PILOT_PROTOCOL.md)). NULL means the id is not in the pilot. `withdrawn` is the row left after their sessions and raw files are deleted.

### `sessions`
- `session_id` (PK), `student_id` (FK), `started_at`, `ended_at`
- `need` — the student-selected need
- `available_time_seconds`, `context_json` — time budget and non-sensor context
- `quality_status`, `recommendation_method`
- `device`, `firmware_version`, `contract_version`, `notes`

### `sensor_recordings`
- `recording_id` (PK), `session_id` (FK), `path` (raw CSV), `contract_version`
- `sampling_rate_hz`, `device`, `firmware_version`, `received_at`
- Keeps raw readings in CSV; this table only links the file and records the sampling-rate metadata.

### `activities`
- `activity_id` (PK), `name`, `category`, `default_duration_seconds`, `active`
- Seeded from the configurable catalogue (`Database.seed_activities`); idempotent.

### `recommendations`
- `recommendation_id` (PK), `session_id` (FK), `student_id`, `created_at`
- `need`, `available_time_seconds`
- `activity_id`, `score`, `rank`, `reason`, `method`, `quality_status`
- `accepted`, `accepted_at`

### `feature_windows`
- `feature_window_id` (PK), `session_id` (FK), `phase` (`pre`/`post`, CHECK), `window_index`
- `start_time_ms`, `end_time_ms`, `feature_version`, `features_json`

### `activity_responses`
- `response_id` (PK), `session_id` (FK), `recommendation_id` (FK), `student_id`
- `activity_id`, `need`, `started_at`, `ended_at`, `duration_seconds`, `completed`
- **Subjective** (separate): `subjective_helped`, `subjective_rating`, `subjective_notes`, `subjective_score`
- **Physiological** (separate): `physiological_score`, `physiological_reliable`, `physiological_features_json`
- `response_method`, `created_at`

### `personalization_updates`
- `update_id` (PK), `student_id`, `activity_id`, `need`, `response_id` (FK)
- `observed_subjective`, `observed_physiological` — which signals counted toward the profile
- `created_at`

## How a student's profile updates after a valid session

1. `create_session` records the anonymous student, need, available time, and context.
2. `log_recommendation` records the recommended activity, score, reason, and method.
3. `log_feature_window(phase="pre"|"post", ...)` records each captured feature window.
4. `log_response(analysis, ...)` writes the separated subjective and physiological outcomes and a matching `personalization_updates` row.
5. `load_profile(student_id)` rebuilds a `PersonalizationProfile` from stored outcomes; `personalized_score` then adjusts activity rankings using shrink-to-prior scoring (`docs/RECOMMENDATION_ENGINE.md`).

A response with no subjective feedback and an unreliable physiological window records no observation in `personalization_updates`, so it cannot distort future rankings.

## Data integrity

- Foreign keys are enabled for every connection.
- Raw records are preserved even if later feature calculations change, subject to consent and retention rules.
- Do not store a response score without documenting how it was calculated (the response method/version is stored on each row).
- Export data with anonymized identifiers and units in column names or metadata.
