# MindMitra Model 1 — Roadmap

## Goal

Build a reproducible Jupyter Notebook that trains and evaluates a three-class model using MindMitra wearable sensor readings.

**Target labels**
- `NORMAL`
- `MEDIUM`
- `NOT_NORMAL`

**Notebook deliverable:** `MindMitra_State_Classification.ipynb`

**Current dataset:** `mindmitra_sensor_3class_synthetic.csv`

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

## Phase 2 — Dataset Inspection and Quality

- [ ] Load the CSV and display its shape, columns, types and sample rows.
- [ ] Confirm the target column is `label`.
- [ ] Verify the three expected labels and inspect class balance.
- [ ] Check missing values, duplicate rows, non-numeric values and infinite values.
- [ ] Inspect timestamps and sort records chronologically.
- [ ] Review suspicious sensor readings without silently treating them as valid.
- [ ] Exclude `time_ms` and `label` from predictive features.

**Completion criteria:** Data-quality findings are visible in the notebook, and any cleaning decisions are documented.

## Phase 3 — Exploratory Data Analysis

- [ ] Plot the class distribution.
- [ ] Plot histograms for the sensor features.
- [ ] Compare feature distributions across labels with box plots.
- [ ] Generate a correlation heatmap.
- [ ] Display descriptive statistics overall and by class.
- [ ] Write brief Markdown observations based on the actual plots.

**Completion criteria:** The notebook explains what is present in the dataset without assuming the labels reflect genuine psychological states.

## Phase 4 — Preprocessing and Data Splitting

Use these candidate input features:

`ir, bpm, gsr_adc, ax, ay, az, gx, gy, gz, accel_magnitude`

- [ ] Separate `X` from `y`.
- [ ] Keep `time_ms` out of `X`; retain it only for chronological ordering.
- [ ] Sort records by timestamp before splitting.
- [ ] Split chronologically into approximately 70% training, 15% validation and 15% test data.
- [ ] Fit imputers and scalers on training data only using scikit-learn pipelines.
- [ ] Check that all three classes are represented in each split; document any limitation if chronological ordering prevents this.
- [ ] Do not use the test set for model selection.

**Completion criteria:** The split and preprocessing strategy are reproducible and avoid preprocessing leakage.

## Phase 5 — Train Candidate Models

Train and compare:
1. Random Forest Classifier
2. Extra Trees Classifier
3. HistGradientBoosting Classifier, if compatible with the installed scikit-learn version

- [ ] Set random seeds where supported.
- [ ] Keep preprocessing inside each model pipeline.
- [ ] Train on the training set.
- [ ] Compare models using validation macro-F1.
- [ ] Select the final candidate using validation results only.
- [ ] Keep the model configuration and comparison table in the notebook.

**Completion criteria:** The chosen model is selected from validation results, not from test performance.

## Phase 6 — Final Evaluation and Error Analysis

- [ ] Evaluate the selected model once on the untouched test set.
- [ ] Report accuracy, macro precision, macro recall and macro-F1.
- [ ] Report per-class precision, recall, F1-score and support.
- [ ] Display a classification report and confusion matrix.
- [ ] Inspect misclassified examples.
- [ ] Display feature importance when supported by the selected model.
- [ ] Investigate suspiciously high scores and possible synthetic-data shortcuts.
- [ ] Explain why synthetic test metrics do not establish real-world performance.

**Completion criteria:** All metrics are generated by executed code, and the notebook does not hardcode or invent results.

## Phase 7 — Save Model and Artifacts

Create an `artifacts/` directory and save:
- [ ] `mindmitra_state_classifier.joblib` — complete fitted preprocessing and model pipeline
- [ ] `metrics.json` — actual test metrics
- [ ] `classification_report.txt`
- [ ] `confusion_matrix.png`
- [ ] `feature_importance.csv`, if supported
- [ ] `model_metadata.json` — feature names, class names, dataset filename, training date, library versions and actual metrics

**Completion criteria:** The saved model can be reloaded and used without repeating training.

## Phase 8 — Prediction Demo and Tests

- [ ] Create an inference function inside the notebook.
- [ ] Validate required input columns and numeric values.
- [ ] Return one of `NORMAL`, `MEDIUM` or `NOT_NORMAL`.
- [ ] Return class probabilities if the chosen model supports them; do not describe them as calibrated unless calibration is evaluated.
- [ ] Demonstrate predictions on sample rows.
- [ ] Test that the saved pipeline reloads and produces an allowed class label.
- [ ] Explain how to run the notebook from top to bottom in Jupyter or VS Code.

**Completion criteria:** The notebook executes end-to-end and the saved pipeline accepts correctly formatted sensor features.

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
