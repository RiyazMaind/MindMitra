# Next Steps

**Snapshot: 2026-10-24** — after Model 2 (activity helpfulness predictor) was implemented, trained, and wired into the recommendation loop on synthetic data.

## Where the project stands

The full closed loop now exists in software and is tested end-to-end **against simulated data and simulated sessions**:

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

- [ ] Flash `firmware/esp32_s3_mindmitra/` and confirm all three sensors on the physical board.
- [ ] Verify `SerialCapture` end-to-end against the physical ESP32-S3 (the parser is unit-tested with fixtures only).
- [ ] Close the open Phase 1 validations: motion-chip identity (`WHO_AM_I` is `0x70`, not the expected MPU6050 value — scale factors are provisional until confirmed), PPG heart-rate estimate vs a reference/manual count, GSR electrical range and baseline stability.
- [ ] Run a repeatable 2–5 minute collection; record dropped-row count and re-check the 11-field contract against the device, not the fixture.
- [ ] Save at least one real recording into `data/raw/` with its manifest (device, firmware version, contract version) so it becomes a permanent fixture.

**Exit criteria:** a real capture passes the existing quality pipeline (`app/processing/quality.py`) with a documented quality status, and `tests/test_firmware_output.py`'s fixture is confirmed to match real output byte-for-byte.

**Pitfall to expect:** synthetic rows are clean by construction. Real rows will show railed values, contact loss, motion artifacts, and dropouts the simulator never produces. That is the point of doing this step first.

## Step 2 — Model 1 reality check on real windows (measure, don't retrain yet)

Model 1's 0.88 synthetic accuracy rests almost entirely on two features the generator shifted by class (`bpm` + `gsr_adc` alone reach 0.89). Real physiology will not separate that neatly. Find out *how much* it degrades before changing anything.

- [ ] Run `StateEstimator` over the real recordings from Step 1; log the label distribution and per-window confidence.
- [ ] Collect short, *consented, documented* reference segments (rest, light movement, after stairs, talking vs quiet) — these are recording **conditions**, not psychological labels, and must be described as such.
- [ ] Report: confidence distribution, fraction of windows below `MODEL2["min_state_confidence"]`, and how often the estimator's output tracks the recording condition vs motion/contact artifacts.
- [ ] Decide, with evidence, one of: (a) Model 1 is usable as a coarse context signal now; (b) it needs per-person baselines first (roadmap Phase 3, open item); or (c) it needs relabelled real data and a retrain (Step 6).

**Exit criteria:** a short written finding — even a damning one — with the numbers behind it. A confident "it collapses on real data" is a successful outcome of this step.

**Do not** retrain Model 1 before this finding exists; otherwise there is no baseline to measure improvement against.

## Step 3 — Make the closed loop reachable by a person

The advisor currently lives behind the programmatic API (`DashboardService.with_advisor(db)`); the Streamlit UI does not use it yet.

- [ ] Wire the guided session UI (`app/dashboard/guided_ui.py`) to `DashboardService.with_advisor(db)`: feeling → recommendation (with state context when available) → timed guide → feedback → logged session.
- [ ] Show the recommendation's reason and method honestly in the UI — including *when the state was not used* (poor quality, low confidence, no artifact), reusing the engine's existing reason strings rather than inventing UI copy.
- [ ] Add the open roadmap item: CSV export of session history (students should be able to get their own data).
- [ ] Add a "reset my history" control — a student's personalization data is theirs to delete ([SAFETY_PRIVACY.md](SAFETY_PRIVACY.md)).

**Exit criteria:** a person who has never seen the code can complete a full session on real hardware and find their exported data afterwards.

## Step 4 — Consented pilot: real closed-loop sessions

This is the step the whole project has been building toward, and the only source of honest Model 2 training data.

- [ ] Write the pilot protocol first (who, how many, how many sessions each, what is recorded, retention, withdrawal) — see [SAFETY_PRIVACY.md](SAFETY_PRIVACY.md). Consent status is already a schema field; use it.
- [ ] Run the pilot: each session records the state context (or its absence), the recommendation and its method, the activity, completion, and separate subjective + physiological outcomes — all via the existing schema, no new tables needed.
- [ ] Track data-coverage counts weekly: sessions per student, share with subjective feedback, share with reliable physiological windows, share with a usable state.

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
