# Next Steps

**Snapshot: 2026-10-26** — after Model 2 (activity helpfulness predictor) was implemented on synthetic data **and** the first physical-hardware capture (Step 1) was completed on one ESP32-S3.

## Where the project stands

The full closed loop now exists in software and is tested end-to-end **against simulated data and simulated sessions**:

- **Hardware path (Step 1, 2026-10-26):** the reference firmware was flashed and a 180 s real capture (4502 accepted rows) was consumed by `SerialCapture`; the 11-field contract matched byte-for-byte and the quality status was documented. Sensor calibration (PPG vs reference, GSR stability, exact motion scales) remains open.

- **Model 1** classifies sensor windows into sensor-pattern categories (`NORMAL` / `MEDIUM` / `NOT_NORMAL`) — trained on synthetic sensor data.
- **Model 2** predicts expected helpfulness of an activity for *this* student in *this* moment (state + need + activity + the student's own shrunk history) and re-ranks need-fitting recommendations — trained on a *simulated* interaction dataset with a documented hidden ground truth.
- The offline policy report (rules → 0.596, history → 0.750, Model 2 → 0.752, oracle ceiling → 0.882) validates the **pipeline**, not real-world effectiveness.
- 523 tests pass. Every safety rule (need stays primary, state is context only, blend cap, graceful fallback, provenance logging) is test-enforced.

**The critical path from here is one sentence: replace simulated inputs with real ones — hardware readings first, real students' sessions second.** Every step below serves that sentence, in order.

> Nothing in this document changes the standing rules: the student selects the need, physiology never does; a state label is a sensor-pattern category, never a diagnosis; and no synthetic metric may be quoted as real-world performance.

## Step 0 — Commit and tag the Model 2 work ✅ (completed 2026-10-24)

Nothing was committed yet. Before new work starts, land the current state so it can be diffed and reverted safely.

- [x] Created branch `feature/model2-advisor` (off `model1-training`).
- [x] Committed in logical chunks: advisor modules → engine blend → DB migration 2 → generator/trainer/notebook/artifacts → dashboard wiring → docs.
- [x] Tagged `model2-synthetic-v1` — the synthetic-data baseline every later real-data result is compared against.

**Exit criteria:** `git status` clean; the full test suite passes at the committed HEAD (523 passed). *(A fresh-clone reinstall check remains a nice-to-have.)*

## Step 1 — Hardware-in-the-loop: flash, capture, verify

Nothing downstream is trustworthy until real readings flow through the real pipeline. This is the oldest open work in [ROADMAP.md](ROADMAP.md) (Phases 1–3) and it blocks everything after it.

- [x] Flash `firmware/esp32_s3_mindmitra/` and confirm all three sensors on the physical board. *(2026-10-26: built with arduino-cli 1.5.1 / esp32 core 3.3.12 and flashed to COM6; hash verified; boot identity matches `esp32-s3-mindmitra-0.1.0` / `esp32-11field-v1`. MAX30102, MPU6050 and GSR all initialised.)*
- [x] Verify `SerialCapture` end-to-end against the physical ESP32-S3 (the parser is unit-tested with fixtures only). *(5 s window: 125 accepted readings, 4 diagnostics skipped, 0 wrong/malformed, no transport error.)*
- [~] Close the open Phase 1 validations: motion-chip identity (`WHO_AM_I` is `0x70`, not the expected MPU6050 value — scale factors are provisional until confirmed), PPG heart-rate estimate vs a reference/manual count, GSR electrical range and baseline stability.
  - [x] `WHO_AM_I = 0x70` confirmed live (MPU6500/MPU9250-family; exact chip and scales still open).
  - [ ] PPG heart-rate estimate vs a reference/manual pulse count — **still open** (bpm is present but heuristic, zero 33.3% of the capture, max 138.6).
  - [~] GSR range/baseline measured: raw ADC 0–1763, but 29.1% of rows rail-low and the quartile means drifted 325 → 694. **Not stable yet.**
- [x] Run a repeatable 2–5 minute collection; record dropped-row count and re-check the 11-field contract against the device, not the fixture. *(180 s: 4502 accepted rows, 0 rejected / wrong-field / malformed, 180 diagnostic lines skipped, one 576 ms device-time gap ≈ 14 samples. Header matched `HEADER_ROW` byte-for-byte; all 4502 rows had 11 fields and parsed OK.)*
- [x] Save at least one real recording into `data/raw/` with its manifest (device, firmware version, contract version) so it becomes a permanent fixture. *(Session `session-20261026T085429-8b0679ad` + `.manifest.json`; checked-in excerpt `tests/fixtures/esp32_s3_mindmitra_real_20261026.csv` and a contract test.)*

**Result (one board, one bench capture):** the quality pipeline completed with a documented status: **47.2% of readings passed**; the only reading-level failures were `bpm_unavailable` (1501 rows, 33.3%) and `gsr_adc_rail_low` (1309 rows, 29.1%); 84 of 91 motion windows passed (5 `gyro_bias_suspected`, 1 `movement_high`, 1 `insufficient_motion_samples`).

**Exit criteria:** met for hardware/pipeline verification — the real capture ran through `app/processing/quality.py` with its status recorded, and the checked-in real fixture's header matches the device byte-for-byte. Two sensor-calibration validations remain open: PPG vs a manual/reference count, and GSR contact/baseline stability.

**Pitfall confirmed:** real rows showed exactly what the simulator never produces — GSR rail-low periods, intermittent bpm dropouts/spikes, and a device-time gap. The quality layer flagged them rather than hiding them.

## Step 2 — Model 1 reality check on real windows (measure, don't retrain yet)

Model 1's 0.88 synthetic accuracy rests almost entirely on two features the generator shifted by class (`bpm` + `gsr_adc` alone reach 0.89). Real physiology will not separate that neatly. Find out *how much* it degrades before changing anything.

- [x] Run `StateEstimator` over the real recordings from Step 1; log the label distribution and per-window confidence.  
  **Measured on real capture:** `data/raw/session-20261026T085429-8b0679ad.csv` (4502 rows, 180s, contract `esp32-11field-v1`). 90 windows of 50: **NORMAL 69/90 (76.7%)**, **MEDIUM 18/90 (20.0%)**, **NOT_NORMAL 3/90 (3.3%)**. Confidence min/median/max **0.415/0.603/0.644** (sklearn `InconsistentVersionWarning` on load but loads successfully).
- [ ] Collect short, *consented, documented* reference segments (rest, light movement, after stairs, talking vs quiet) — these are recording **conditions**, not psychological labels, and must be described as such. *(In progress.)*
- [x] Report: confidence distribution, fraction of windows below `MODEL2["min_state_confidence"]`, and how often the estimator's output tracks the recording condition vs motion/contact artifacts.  
  Windows below `MODEL2["min_state_confidence"]=0.4`: **0/90**. Tracking vs artifacts/condition not yet fully characterized without labeled reference segments (see above).
- [x] Decide, with evidence, one of: (a) Model 1 is usable as a coarse context signal now; (b) it needs per-person baselines first (roadmap Phase 3, open item); or (c) it needs relabelled real data and a retrain (Step 6).  
  **Decision:** **(a)** Model 1 is usable as a coarse context signal now — need remains primary, blend cap enforced (config `MODEL2.blend_weight=0.4`, graceful fallback), estimator must remain context-only. Confidence calibration and condition-tracking still open.

**Exit criteria:** a short written finding — even a damning one — with the numbers behind it. A confident "it collapses on real data" is a successful outcome of this step.  
**Finding:** On real windows it does *not* collapse catastrophically (mostly NORMAL, no windows below min confidence), but distribution is skewed; treat as coarse context only. Condition-tracking vs artifacts still needs consented reference segments.

**Do not** retrain Model 1 before this finding exists; otherwise there is no baseline to measure improvement against.

## Step 3 — Make the closed loop reachable by a person

The advisor currently lives behind the programmatic API (`DashboardService.with_advisor(db)`); the Streamlit UI does not use it yet.

- [x] Wire the guided session UI (`app/dashboard/guided_ui.py`) to `DashboardService.with_advisor(db)`: feeling → recommendation (with state context when available) → timed guide → feedback → logged session. (Falls back gracefully if advisor artifacts missing.)
- [x] Show the recommendation's reason and method honestly in the UI — including *when the state was not used* (poor quality, low confidence, no artifact), reusing the engine's existing reason strings rather than inventing UI copy. (`_render_active` shows `started.recommendation.reason` and the engine sets `method`/`state` accordingly.)
- [x] Add the open roadmap item: CSV export of session history (students should be able to get their own data). (Added `export_student_data_csv` and download button in guided UI summary.)
- [x] Add a "reset my history" control — a student's personalization data is theirs to delete ([SAFETY_PRIVACY.md](SAFETY_PRIVACY.md)). (Added `reset_student_history` and UI control; deletes responses/recommendations/sessions/updates/student record.)

**Exit criteria:** a person who has never seen the code can complete a full session on real hardware and find their exported data afterwards. (UI wired through advisor/service with export/reset.)

## Step 4 — Consented pilot: real closed-loop sessions

This is the step the whole project has been building toward, and the only source of honest Model 2 training data.

- [x] Write the pilot protocol first (who, how many, how many sessions each, what is recorded, retention, withdrawal) — see [SAFETY_PRIVACY.md](SAFETY_PRIVACY.md). Consent status is already a schema field; use it. *(2026-11-02: [PILOT_PROTOCOL.md](PILOT_PROTOCOL.md). Status values `granted` / `withdrawn` are enforced. A pilot start requires `granted` on a pseudonymous id and refuses the simulator before any window is read. Withdrawal deletes sessions and in-directory raw files and keeps the id as `withdrawn`; erase also removes the id. Retention is local, immediate on withdrawal, otherwise 12 months after the last session.)*
- [ ] Run the pilot: each session records the state context (or its absence), the recommendation and its method, the activity, completion, and separate subjective + physiological outcomes — all via the existing schema, no new tables needed. **Not started.** Choosing Serial (ESP32) makes a consented start pause the live reader and capture both windows from the wrist device. The simulator choice is a demo: the activity runs and nothing is stored. Dry-run the serial path once on the board, then enroll.
- [~] Track data-coverage counts weekly: sessions per student, share with subjective feedback, share with reliable physiological windows, share with a usable state. Report command is `python -m app.pilot --db data/mindmitra.db` (granted students only; definitions in the protocol). Weekly runs start once sessions exist.

**Exit criteria:** a few hundred logged sessions with a documented consent trail and a coverage report.

**Size expectation:** personalization needs *per-student repetition* (the same student meeting the same activity in similar moments), not just many one-off students. Ten students × 30 sessions is far more valuable for Model 2 than 300 students × 1 session.

## Step 5 — Define the evaluation protocol *before* looking at results

Roadmap Phase 10's first open item, and deliberately placed before Step 6: writing the evaluation after seeing the numbers is how honest metrics die.

- [ ] Fix the primary metric now: mean realized helpfulness and regret against the rules-only and history-only baselines, computed on held-out **chronological** sessions per student (the offline machinery in `train_model2.evaluate_policies` already does this on the simulator — it must consume real logs unchanged).
- [ ] Define the data splits and the minimum coverage before any retraining.
- [ ] Define what result would justify shipping Model 2 on real data, and what result would justify turning it off (e.g. "Model 2 must beat history-only by a pre-declared margin; if not, ship Phase B alone").

**Exit criteria:** a short protocol document with numbers in it, committed to the repo before Step 6 begins.

## Step 6 — Retrain on real data, honestly compared

- [ ] Retrain Model 2 on the pilot logs using the same notebook (`MindMitra_Activity_Recommendation.ipynb`) — the feature schema, splits, and policy report are deliberately unchanged so the synthetic and real runs are comparable.
- [ ] Retrain Model 1 on real, condition-labelled recordings (roadmap Phase 9 for `model_training/`) — including per-person baselines if Step 2 recommended them.
- [ ] Report both results side by side with the tagged synthetic baseline from Step 0, and update `artifacts/` metadata + `limitations` strings to say which dataset produced each artifact.
- [ ] Keep the synthetic generator: it is now the pipeline's regression test, not a source of claims.

**Exit criteria:** artifacts whose metadata names a real dataset, with the same policy report showing real numbers — better or worse than the synthetic ones, reported either way.

## Step 7 — Monitoring, calibration, and safety upkeep

- [ ] Calibrate Model 1 confidences (flagged uncalibrated in the Model 1 roadmap notes); the 0.4 confidence floor should be re-derived from real confidence distributions, not kept by default.
- [ ] Add drift checks: state-label distribution and prediction-confidence drift per device; Model 2's helpfulness distribution over time.
- [ ] Re-run the shrinkage/minimum-observation gates with real coverage numbers (they were set a priori at `prior_weight=3`, `min_observations=2`).
- [ ] Periodic safety review: consent states, retention, export, deletion ([SAFETY_PRIVACY.md](SAFETY_PRIVACY.md)).

## Step 8 — Repo hygiene (parallelizable, low risk)

- [ ] CI (e.g. GitHub Actions) running `python -m pytest` on push.
- [ ] Lint/format baseline (ruff) and a pre-commit hook.
- [ ] Decide whether binary artifacts belong in git or in a release/registry; if kept in git, record their sha256 in the metadata (already written) in a checked-in index.

## What NOT to do

- Do not quote synthetic metrics (0.88 accuracy, 0.752 helpfulfulness) as real-world performance — the artifacts' own `limitations` strings exist to stop exactly this.
- Do not let a state label drive a recommendation on its own; the need stays primary, and the blend cap stays.
- Do not retrain on real data before Steps 2 and 5 — without a measured baseline and a pre-written protocol, an improvement claim is unfalsifiable.
- Do not describe sensor-pattern categories as stress, wellbeing, or any psychological state, in code, docs, or UI copy.
- Do not use WESAD as MindMitra's training data; it is for separate signal-processing experiments only (roadmap Phase 10 note).

## How this document relates to the roadmaps

- [Implementation Roadmap](ROADMAP.md) remains the phase-by-phase plan; this document sequences *what to do next* and which open roadmap items unblock which.
- [Model 1 training roadmap](../model_training/roadmap.md) tracks the state-classification notebook's phases (Phase 9 — real recordings — is the Model 1 counterpart of Steps 1–2 and 6).
- [Recommendation Engine](RECOMMENDATION_ENGINE.md) documents the Phase C design these steps exercise.
