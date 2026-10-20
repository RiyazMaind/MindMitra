# MindMitra Model 1 — Roadmap

## Goal

Build a reproducible Jupyter Notebook that trains and evaluates a three-class model using MindMitra wearable sensor readings.

**Target labels**
- `NORMAL`
- `MEDIUM`
- `NOT_NORMAL`

**Notebook deliverable:** `MindMitra_State_Classification.ipynb`

**Inspected dataset (Phases 1-3):** `mindmitra_sensor_3class_synthetic.csv`
**Training dataset (Phase 4+):** `mindmitra_sensor_interleaved_sessions.csv` — the same 6,000 rows re-laid into interleaved sessions by `generate_interleaved_dataset.py`; see `data/README_interleaved_sessions.md`

> **Important:** The current dataset is synthetic. It is suitable for testing the data-processing and model-training workflow, but its labels are not verified human wellbeing states. Results from it must not be presented as real-world accuracy.

---

## Phase 1 — Project Setup ✅ (completed 2026-10-20)

- [x] Inspect the existing project structure and locate the CSV dataset.
- [x] Create or confirm a suitable project folder for the notebook.
- [x] Confirm the dataset contains these columns:

  `time_ms, ir, bpm, gsr_adc, ax, ay, az, gx, gy, gz, accel_magnitude, label`

- [x] Set up a Python environment and install the required packages: `pandas`, `numpy`, `matplotlib`, `seaborn`, `scikit-learn`, `joblib`, and `jupyter`.
- [x] Make dataset and artifact paths configurable and relative to the project.

**Completion criteria:** The notebook opens and can load the dataset without relying on machine-specific absolute paths.

**Notes**
- Structure created: `notebooks/MindMitra_State_Classification.ipynb`, `artifacts/`, `config.py`, `requirements.txt`, `README.md`.
- All paths live in `config.py` and resolve relative to the project; overridable via `MINDMITRA_DATASET_PATH` and `MINDMITRA_ARTIFACTS_DIR`.
- Notebook executed end-to-end (5 code cells, no errors): 6,000 rows × 12 columns, no missing/unexpected columns, all three labels present.
- Verified from three working directories (repository root, `model_training/`, `notebooks/`) — all resolve to the same project root.
- Installed `seaborn 0.13.2`; already present: `pandas 3.0.3`, `numpy 2.4.4`, `scikit-learn 1.9.0`, `matplotlib 3.10.9`, `joblib 1.5.3`, JupyterLab 4.5.7 / notebook 7.5.6.
- `python -m nbconvert --to notebook --execute --inplace <notebook>` is the working headless execution command (`jupyter` launcher scripts are not on PATH).

## Phase 2 — Dataset Inspection and Quality ✅ (completed 2026-10-20)

- [x] Load the CSV and display its shape, columns, types and sample rows.
- [x] Confirm the target column is `label`.
- [x] Verify the three expected labels and inspect class balance.
- [x] Check missing values, duplicate rows, non-numeric values and infinite values.
- [x] Inspect timestamps and sort records chronologically.
- [x] Review suspicious sensor readings without silently treating them as valid.
- [x] Exclude `time_ms` and `label` from predictive features.

**Completion criteria:** Data-quality findings are visible in the notebook, and any cleaning decisions are documented.

**Findings (notebook cells `cell-md-phase2` … `cell-md-p2-findings`, all executed)**
- 6,000 rows × 12 columns, dtypes correct. 0 missing cells, 0 duplicate rows, 0 duplicate timestamps, 0 non-numeric feature values, 0 infinite values, 0 constant columns.
- Target `label` present and perfectly balanced: 2,000 rows per class (33.33% each).
- `time_ms`: strictly increasing, uniform 1,000 ms step (1 Hz), span 5,999 s, no gaps; already chronological so the defensive sort was a no-op.
- Flagged readings (kept, not corrected or dropped): `gsr_adc == 4095` in 62 rows (12-bit ceiling saturation), `gsr_adc == 500` in 7 rows, `bpm` exactly 55 in 21 rows and 145 in 4 rows (looks clamped). No implausible bpm, no non-positive `ir`, `accel_magnitude` consistent with `sqrt(ax²+ay²+az²)`, longest constant run = 2 samples (no stuck channel).
- `PREDICTIVE_FEATURES` = the 10 sensor columns; `time_ms` and `label` excluded and asserted.

**⚠ Major confound carried forward**
- Labels occupy three contiguous time blocks: rows 0–1999 `NORMAL`, 2000–3999 `MEDIUM`, 4000–5999 `NOT_NORMAL` — label and clock time are perfectly confounded in this synthetic file.
- A strict chronological 70/15/15 split gives train = `NORMAL` 2,000 + `MEDIUM` 2,000 + `NOT_NORMAL` 200, **val = `NOT_NORMAL` only (900), test = `NOT_NORMAL` only (900)**. Three-class macro-F1 is undefined on validation/test, and an always-`NOT_NORMAL` predictor would score perfectly.
- Nothing was dropped or relabelled; Phase 4 must choose and document a split strategy that acknowledges this (see the Phase 4 note).

## Phase 3 — Exploratory Data Analysis ✅ (completed 2026-10-20)

- [x] Plot the class distribution.
- [x] Plot histograms for the sensor features.
- [x] Compare feature distributions across labels with box plots.
- [x] Generate a correlation heatmap.
- [x] Display descriptive statistics overall and by class.
- [x] Write brief Markdown observations based on the actual plots.

**Completion criteria:** The notebook explains what is present in the dataset without assuming the labels reflect genuine psychological states.

**Notes (figures actually inspected, not assumed)**
- Cells `cell-code-p3-dist` … `cell-code-p3-stats` produce 4 figures: class distribution, 10 pooled histograms, 10 box plots by class, and a 10×10 Pearson heatmap, plus overall and per-class statistics tables. Each figure was extracted and viewed before the observations were written.
- Class distribution: exactly 2,000 rows per class (33.3% each) → no imbalance handling needed.
- Separation lives mainly in `bpm` (means 72.1 / 89.9 / 108.3) and `gsr_adc` (1,496 / 2,298 / 3,131), with overlapping ranges — no single threshold separates the classes. `ir` overlaps almost completely; accelerometer/gyro medians are identical across classes but their **spread widens** with class (gx std 1.62 → 2.04 → 2.57), i.e. class information there is variance, not mean.
- Correlation: `az` ↔ `accel_magnitude` = **1.00** (redundant column — with ax/ay ≈ 0, magnitude ≈ rescaled az); `bpm` ↔ `gsr_adc` = 0.70, which is partly class-mixing rather than within-class physiology; all other pairs |r| ≤ 0.05.
- Pooled histograms confirm the Phase 2 boundary findings (`gsr_adc` floor 500 / ceiling 4,095; `bpm` shoulders at 55/145) and show no sentinel spikes or missing-value gaps.
- Observations cell explicitly states these are properties of the synthetic generator, not evidence of real state tracking.
- Fixed during review: count annotations collided with the plot title (added axis headroom); per-class min/max table was rounded to 0 decimals (now 3).
- **Re-run note:** all Phase 3 cells read `config.DATASET_PATH`, so when Phase 4 introduces the interleaved-session dataset the plots regenerate automatically — but the observations markdown must be refreshed against the new figures.

## Phase 4 — Preprocessing and Data Splitting ✅ (completed 2026-10-20)

Use these candidate input features:

`ir, bpm, gsr_adc, ax, ay, az, gx, gy, gz, accel_magnitude`

- [x] Separate `X` from `y`.
- [x] Keep `time_ms` out of `X`; retain it only for chronological ordering.
- [x] Sort records by timestamp before splitting.
- [x] Split chronologically into approximately 70% training, 15% validation and 15% test data.
- [x] Fit imputers and scalers on training data only using scikit-learn pipelines.
- [x] Check that all three classes are represented in each split; document any limitation if chronological ordering prevents this.
- [x] Do not use the test set for model selection.

> **⚠ Blocker from Phase 2:** labels are written as three contiguous time blocks, so a strict chronological 70/15/15 split puts **only `NOT_NORMAL`** in both validation and test (train: 2,000/2,000/200). Phase 4 must explicitly choose and document a strategy — e.g. keep the chronological split and state that the resulting metrics are uninformative, use a stratified split with its leakage caveat (rows within a block are contiguous and highly similar), or rebuild the dataset with interleaved, session-based recording blocks (closest to real multi-session data). Do not silently produce a split that hides this.

> **✅ Decision (2026-10-20, applied in Phase 4): build an interleaved-session dataset.** Phase 4 will add a small generator that writes a **new** CSV with alternating session blocks per class (the original `mindmitra_sensor_3class_synthetic.csv` stays untouched and documented). With interleaved sessions, a chronological 70/15/15 split contains all three classes in every split, the roadmap's chronological-split rule stays intact, and the structure mirrors the real multi-session recording planned for Phase 9. The generated file must record its generator, seed, session layout and synthetic-data disclaimer, and the original file's limitations still apply (no real-world accuracy claims).

**Completion criteria:** The split and preprocessing strategy are reproducible and avoid preprocessing leakage.

**Notes (all numbers from executed notebook cells `cell-code-p4-load` … `cell-code-p4-leak`)**
- Training file switched to `data/mindmitra_sensor_interleaved_sessions.csv`, generated by `model_training/generate_interleaved_dataset.py` (seed 42, sessions of 100 rows). Executed check confirms it contains the **same sensor values** as the original file — only row order and `time_ms` differ — with labels still 2,000 per class. Original CSV untouched; provenance + sha256 in `data/README_interleaved_sessions.md`.
- Structure verified: 60 contiguous sessions × 100 rows, 20 per class, 0 adjacent sessions sharing a class, uniform 1 Hz (0 irregular steps), strictly monotonic, boundaries at rows 4,200 / 5,100 landing exactly on session boundaries → **no session straddles a split**.
- Split: train 4,200 (70%) / validation 900 (15%) / test 900 (15%), positional after sorting by `time_ms` (deterministic, no seed). Class counts 1,400 per class in train and 300 per class in validation/test → **all three classes in every split**, exactly balanced. Documented limitation: that balance is by construction, not a real-data property.
- Preprocessing: `make_preprocess()` = median imputer + `StandardScaler`, embedded in every model pipeline (Phase 5) and fitted on training rows only. Evidence: train mean = 0 / std = 1 exactly for all 10 features, while validation means sit in −0.046…0.026 and stds in 0.956…1.096. Leakage demo: fitting the scaler on all rows shifts scales by up to 1.742% (`gz`) and means by up to 21.09 (`ir`) — kept out by the pipeline.
- Missing values in `X`: 0 → imputer is a no-op on this file, retained for Phase 9 dropouts.
- Test set explicitly held out: never fitted, never tuned on; Phase 5 selects on validation macro-F1 only.
- Tests: `tests/test_interleaved_dataset.py` (19 tests) — full repository suite **440 passed**.
- Carried limitation: all splits come from the same synthetic generator over the same 6,000 source rows, so Phase 5-6 metrics describe this synthetic pipeline only.

## Phase 5 — Train Candidate Models ✅ (completed 2026-10-20)

Train and compare:
1. Random Forest Classifier
2. Extra Trees Classifier
3. HistGradientBoosting Classifier, if compatible with the installed scikit-learn version

- [x] Set random seeds where supported.
- [x] Keep preprocessing inside each model pipeline.
- [x] Train on the training set.
- [x] Compare models using validation macro-F1.
- [x] Select the final candidate using validation results only.
- [x] Keep the model configuration and comparison table in the notebook.

**Completion criteria:** The chosen model is selected from validation results, not from test performance.

**Notes (all numbers from executed cells `cell-code-p5-candidates` … `cell-code-p5-select`; scikit-learn 1.9.0, seed 42)**
- HistGradientBoosting condition satisfied: available and `random_state`-seeding supported by all three candidates.
- Comparison (validation, 900 rows):

  | model | fit (s) | train macro-F1 | val macro-F1 | val accuracy |
  |---|---|---|---|---|
  | RandomForest | 0.69 | 1.0000 | **0.8946** | 0.8944 |
  | HistGradientBoosting | 5.49 | 1.0000 | 0.8921 | 0.8922 |
  | ExtraTrees | 0.39 | 1.0000 | 0.8869 | 0.8867 |

- **Selected: `RandomForest`** (validation macro-F1 0.8946, margin 0.0025 over HistGradientBoosting). Guard cell `cell-code-p5-guard` parses the notebook source and asserts no Phase 5 cell references `X_test`/`y_test` → reported `none`.
- Configuration table kept in the notebook: RF/ET 100 trees, `gini`, `max_features=sqrt`, `bootstrap` True/False, `random_state=42`; HGB `learning_rate=0.1`, `max_iter=100`, `min_samples_leaf=20`, `max_leaf_nodes=31`, `early_stopping=auto`, `random_state=42`; all other parameters at defaults; **no hyperparameter search**, so validation was consulted once per candidate.
- Documented limitations: train macro-F1 is 1.0000 for every candidate (perfect fit on the 42 training sessions) → ~0.11 generalisation gap; the 0.0025 ranking margin is well inside the ~±1% noise of a 900-row validation set, so the top two candidates are not meaningfully separated and RandomForest must not be re-tuned after seeing test results; ~89% reflects synthetic generator separation only.

## Phase 6 — Final Evaluation and Error Analysis ✅ (completed 2026-10-20)

- [x] Evaluate the selected model once on the untouched test set.
- [x] Report accuracy, macro precision, macro recall and macro-F1.
- [x] Report per-class precision, recall, F1-score and support.
- [x] Display a classification report and confusion matrix.
- [x] Inspect misclassified examples.
- [x] Display feature importance when supported by the selected model.
- [x] Investigate suspiciously high scores and possible synthetic-data shortcuts.
- [x] Explain why synthetic test metrics do not establish real-world performance.

**Completion criteria:** All metrics are generated by executed code, and the notebook does not hardcode or invent results.

**Notes (executed cells `cell-code-p6-eval` … `cell-code-p6-shortcuts`; re-run reproduces identical results)**

- **Single test evaluation** on 900 held-out rows with the frozen Phase 5 `RandomForest`: accuracy **0.8800**, macro precision 0.8791, macro recall 0.8800, macro-F1 **0.8794**. Test macro-F1 sits 0.015 below the validation score used for selection (0.8946) — inside the noise of two 900-row sets.
- Per class (300 each): `NORMAL` P 0.9159 / R 0.9433 / F1 0.9294 · `MEDIUM` P 0.8310 / R 0.8033 / F1 0.8169 · `NOT_NORMAL` P 0.8904 / R 0.8933 / F1 0.8918.
- **Confusion matrix:** 283/17/0 · 26/241/33 · 0/32/268. Recall 94.3% / 80.3% / 89.3%. **Zero `NORMAL`↔`NOT_NORMAL` confusions** — all 108 errors (12.0%) involve `MEDIUM` and its neighbour, matching the overlapping class ranges from Phase 3.
- **Errors:** mean model confidence 0.869 on correct rows vs 0.706 on wrong ones; flagged as **uncalibrated** (calibration never evaluated).
- **Feature importance:** Gini — `bpm` 0.4134 + `gsr_adc` 0.3664 = 78%; permutation cross-check on *validation* (10 repeats, seed 42) agrees (`bpm` 0.3665, `gsr_adc` 0.2958, all others ≈0, `ir` −0.0010). Permutation deliberately ran on validation so the test set was not re-used.
- **Shortcut probes (validation only):** most-frequent baseline 0.1667; best single threshold `gsr_adc` 0.5205 / `bpm` 0.5153; **`bpm`+`gsr_adc` alone reaches 0.8912 vs full-model 0.8946 (−0.0034)** → the model is effectively a two-feature detector, and those two features are exactly what the generator shifted by class.
- Dedicated markdown cell `cell-md-p6-limits` explains the five reasons synthetic test metrics do not establish real-world performance, plus what Phase 9 must change.
- Hygiene: test scored exactly once (cell 6.1); Phase 5 guard cell had already proven no selection cell referenced `X_test`/`y_test`; all metrics regenerated by execution, none hard-coded.

## Phase 7 — Save Model and Artifacts ✅ (completed 2026-10-20)

Create an `artifacts/` directory and save:
- [x] `mindmitra_state_classifier.joblib` — complete fitted preprocessing and model pipeline
- [x] `metrics.json` — actual test metrics
- [x] `classification_report.txt`
- [x] `confusion_matrix.png`
- [x] `feature_importance.csv`, if supported
- [x] `model_metadata.json` — feature names, class names, dataset filename, training date, library versions and actual metrics

**Completion criteria:** The saved model can be reloaded and used without repeating training.

**Notes (executed cells `cell-code-p7-save` … `cell-code-p7-inventory`; sizes verified against disk)**
- `mindmitra_state_classifier.joblib` — 6,504,035 bytes: the whole fitted `Pipeline(['preprocess', 'model'])`, so preprocessing and model travel together and cannot be mis-applied at inference time.
- `metrics.json` — 1,039 bytes: test accuracy 0.8800, macro precision 0.8791, macro recall 0.8800, macro-F1 0.8794, full per-class block (300 support each), plus `validation_macro_f1_used_for_selection: 0.8946` and a provenance note stating the test set was not scored again.
- `classification_report.txt` — 757 bytes: Phase 6 report with model/split/dataset/timestamp header and the synthetic-data disclaimer.
- `confusion_matrix.png` — 36,475 bytes (150 dpi) of the executed 3×3 test matrix.
- `feature_importance.csv` — 763 bytes: Gini importance **and** permutation importance mean/std (validation) per feature.
- `model_metadata.json` — 3,423 bytes: features, classes, target/timestamp columns, training + source dataset (generator seed 42, source SHA-256 `97ecf463…`), split design (4,200/900/900), training timestamp, model class + full parameter set, library versions (Python 3.14.3, pandas 3.0.3, numpy 2.4.4, scikit-learn 1.9.0, joblib 1.5.3), actual metrics, and a limitations block.
- **Reload criterion met:** `cell-code-p7-reload` loads the file with `joblib`, predicts 2 training rows per class, and asserts the output is identical to the in-memory model and only contains allowed labels — printed result: `identical: True`, labels `{MEDIUM, NORMAL, NOT_NORMAL}`.
- No new evaluation occurred in this phase: metrics were recomputed from the Phase 6 `test_pred` array, so the test set remains scored exactly once overall.
- Inventory cell prints byte size + SHA-256 prefix for every artifact.

## Phase 8 — Prediction Demo and Tests ✅ (completed 2026-10-20)

- [x] Create an inference function inside the notebook.
- [x] Validate required input columns and numeric values.
- [x] Return one of `NORMAL`, `MEDIUM` or `NOT_NORMAL`.
- [x] Return class probabilities if the chosen model supports them; do not describe them as calibrated unless calibration is evaluated.
- [x] Demonstrate predictions on sample rows.
- [x] Test that the saved pipeline reloads and produces an allowed class label.
- [x] Explain how to run the notebook from top to bottom in Jupyter or VS Code.

**Completion criteria:** The notebook executes end-to-end and the saved pipeline accepts correctly formatted sensor features.

**Notes (executed cells `cell-code-p8-inference` … `cell-code-p8-reload`; 19/19 automated consistency checks on outputs)**

- **Inference API:** `predict_state()` (dict / Series / single-row) and `predict_states()` (batch → `label` + `prob_*` columns). Both validate inputs first: missing required column → `ValueError` naming them; non-numeric value → `ValueError` with the offending values; extra columns ignored **and reported**; `NaN` accepted (pipeline median imputes, result reports `missing_values_imputed`); Phase 2 sensor-range violations (`bpm` 30–220, `gsr_adc` 0–4095, …) produce **warnings only** since hardware units are unconfirmed. Every call re-runs `joblib.load(MODEL_PATH)` — inference always executes the saved artifact, never the in-memory model.
- **Labels:** output restricted to `NORMAL|MEDIUM|NOT_NORMAL`; anything else raises `RuntimeError`, asserted by tests.
- **Probabilities:** `predict_proba` supported → returned with the fixed caveat *"raw forest vote fractions - NOT calibrated probabilities; calibration has not been evaluated"*; test 12 asserts the caveat is attached. No calibration claim anywhere.
- **Demo (test split untouched):** first validation row of each class + two hand-written readings. row 4400 NORMAL → **MEDIUM** (0.57/0.40/0.03 — kept deliberately: first-per-class selection, not cherry-picked, and consistent with Phase 6's "every error involves MEDIUM"); row 4300 MEDIUM → MEDIUM (1.00); row 4200 NOT_NORMAL → NOT_NORMAL (0.93); hand-written calm (bpm 74, gsr 1400) → NORMAL (0.99); hand-written active (bpm 132, gsr 3700) → NOT_NORMAL (0.92). Batch API on the first 6 validation rows returned `NOT_NORMAL ×3, MEDIUM ×2, NOT_NORMAL`.
- **Tests: 12/12 PASS**, hard-`assert`ed so a regression fails the run — 5 rejection paths (missing `bpm`, empty dict, non-numeric `bpm`/`gsr_adc`, two rows in the single API) and 7 acceptance paths (allowed label, extras ignored+reported, 2 NaNs imputed, batch of 25 all allowed, probabilities sum to 1.000000000000, Series input, caveat attached).
- **Reload test:** brand-new `joblib.load` → `Pipeline -> ['preprocess', 'model']`, predicts `NOT_NORMAL` — identical to the API call that re-read the same file — `allowed: True`; both asserted.
- **Run instructions:** `cell-md-p8-howto` documents Jupyter, VS Code and headless modes with commands **verified in this environment**: `python -m jupyterlab` (4.5.7) and `python -m notebook` (7.5.6) start servers; the `jupyter`/`jupyter-lab` launcher EXEs on `PATH` (stale Python 3.12) and `python -m jupyter <subcommand>` both fail with exit 1; `python -m nbconvert --to notebook --execute --inplace` → exit 0 = full pass. Measured complete run: **90.0 s and 89.3 s** (two executions) for 41 code cells.
- **Process note:** a cell-source escaping bug (`\"` inside docstrings) broke the first Phase 8 execution; fixed, then every code cell was `compile()`-checked before re-execution (only exception: `%matplotlib inline` in `cell-code-p3-dist`, valid IPython magic). Notebook re-executed clean: 68 cells, 41 code, 0 errors.

## Phase 9 — Validate With Real Wearable Data

Do not treat the synthetic model as a deployable wellbeing detector.

- [ ] Collect real readings from the ESP32 and sensors.
- [ ] Confirm sensor units, sampling rate, wiring, calibration and valid value ranges.
- [ ] Investigate missing or suspicious readings, including implausible BPM values or a GSR value stuck at zero.
- [ ] Add signal-quality and movement-artifact checks.
- [ ] Collect reliable labels using a documented protocol; keep user-reported feelings separate from sensor-derived outputs.
- [ ] Split evaluation data by session or participant where possible, so closely related readings do not appear in both training and test sets.
- [ ] Retrain and evaluate on real data before making claims about performance.
- [ ] Treat the labels as sensor-pattern categories unless independently validated; do not claim they diagnose stress or another psychological or medical condition.

**Completion criteria:** Real-world performance is measured on data that was not used for training, with limitations clearly documented.

---

## Suggested project structure

```text
mindmitra-ml/
├── data/
│   └── mindmitra_sensor_3class_synthetic.csv
├── notebooks/
│   └── MindMitra_State_Classification.ipynb
├── artifacts/
├── README.md
└── roadmap.md
```

Reuse the existing project structure if one already exists; do not move or overwrite files without checking them first.

## Definition of Done

- [ ] Notebook runs from first cell to last without errors.
- [ ] Data checks and visualizations are included.
- [ ] Three-class training and validation-based model selection are complete.
- [ ] Test metrics and error analysis are generated from actual execution.
- [ ] Model and metadata artifacts are saved and reload successfully.
- [ ] Synthetic-data limitations are clearly stated.
- [ ] A plan exists for collecting and validating real sensor data before deployment.
