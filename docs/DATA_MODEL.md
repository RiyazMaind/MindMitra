# Proposed Local Data Model

Use SQLite for the local prototype. Keep raw sensor data separate from processed features and recommendation outcomes. The schema below is a design proposal; implement incrementally and add migrations rather than treating it as already present.

## `students`

- `student_id` — anonymized local identifier, primary key
- `created_at`
- `consent_status` — where relevant to the evaluation protocol
- Avoid storing names or unnecessary identifying details.

## `sensor_sessions`

- `session_id` — primary key
- `student_id` — nullable/foreign key depending on study design
- `started_at`, `ended_at`
- `device_id`, `firmware_version`, `data_contract_version`
- `transport` — e.g. USB serial
- `notes` — non-sensitive setup notes

## `sensor_readings`

- `reading_id` — primary key
- `session_id` — foreign key
- `device_time_ms`
- `received_at`
- `ir`, `bpm`, `gsr_adc`
- `ax`, `ay`, `az`, `gx`, `gy`, `gz`, `accel_magnitude`
- `quality_flags` — JSON text or normalized related table
- Index by `(session_id, device_time_ms)`.

## `feature_windows`

- `feature_window_id` — primary key
- `session_id`
- `window_start`, `window_end`
- `feature_version`
- PPG features, GSR features, motion features
- `quality_score`, `quality_flags`

## `baselines`

- `baseline_id` — primary key
- `student_id`
- `created_at`, `baseline_version`
- Feature medians/spreads and accepted-window count
- `valid_from`, `valid_to` (optional)

## `activities`

- `activity_id` — primary key
- `name`, `category`, `default_duration_seconds`
- `instructions`, `safety_notes`, `active`

## `recommendations`

- `recommendation_id` — primary key
- `session_id`, `student_id`, `created_at`
- `estimated_state`, `quality_status`, `available_time_seconds`
- `activity_id`, `score`, `reason`, `engine_version`
- `accepted` / `completed` status, where collected

## `activity_responses`

- `response_id` — primary key
- `recommendation_id`, `activity_id`, `student_id`
- `started_at`, `ended_at`, `duration_seconds`
- pre/post feature-window references
- `response_score`, `score_version`, `quality_status`, `notes`

## Data integrity

- Use foreign keys and transactions.
- Keep raw records even if later feature calculations change, subject to consent and retention rules.
- Do not store a response score without documenting how it was calculated.
- Export data with anonymized identifiers and units in column names or metadata.
