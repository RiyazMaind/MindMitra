# MindMitra Model 1 — Training Project

Reproducible Jupyter notebook that trains and evaluates a three-class model from
MindMitra wearable sensor readings (`NORMAL`, `MEDIUM`, `NOT_NORMAL`).

**Deliverable:** `notebooks/MindMitra_State_Classification.ipynb`
**Plan:** see `roadmap.md` for all nine phases.

## Structure

```text
model_training/
├── data/
│   ├── mindmitra_sensor_3class_synthetic.csv
│   └── README.txt
├── notebooks/
│   └── MindMitra_State_Classification.ipynb
├── artifacts/            # model + metrics written in Phase 7
├── config.py             # all dataset/artifact paths (relative, overridable)
├── requirements.txt
├── README.md
└── roadmap.md
```

## Setup

```bash
pip install -r model_training/requirements.txt
```

## Run the notebook

```bash
jupyter notebook model_training/notebooks/MindMitra_State_Classification.ipynb
```

or open it in VS Code and **Run All**. The notebook finds its own project root
by walking up from the working directory, so no absolute paths are required; it
can be started from the repository root, from `model_training/`, or from
`model_training/notebooks/`.

Optional path overrides:

```bash
set MINDMITRA_DATASET_PATH=C:\path\to\other.csv
set MINDMITRA_ARTIFACTS_DIR=C:\path\to\artifacts
```

## Status

- [x] Phase 1 - Project setup
- [ ] Phases 2-9 - see `roadmap.md`

## Model 2 - activity helpfulness recommendation

Model 2 takes Model 1's output plus a student's own session history and
recommends an activity: it predicts expected helpfulness in [0, 1] for a
candidate `(sensor-pattern state, need, activity)` with per-student history
features, and the app's recommendation engine blends that prediction into the
rule-based score (need stays primary; the state is context only - see
`docs/RECOMMENDATION_ENGINE.md`).

| Piece | Where |
|---|---|
| Synthetic interaction dataset | `generate_interactions_dataset.py` -> `data/mindmitra_activity_interactions*.csv` + `data/README_interactions.md` |
| Training + offline policy evaluation | `train_model2.py` -> `artifacts/activity_helpfulness_regressor.joblib`, `artifacts/model2_*.json` |
| Notebook (run all) | `notebooks/MindMitra_Activity_Recommendation.ipynb` |
| Shared feature schema (train = serve) | `../app/advisor/features.py` |
| Serving | `../app/advisor/`, `DashboardService.with_advisor(db)` |

```bash
python model_training/generate_interactions_dataset.py   # rebuild synthetic CSVs
python model_training/train_model2.py                    # train, evaluate, save artifacts
```

**Limitation (same as Model 1):** the current interaction dataset is synthetic,
generated from a documented hidden ground truth. The offline policy report
(rules vs history vs Model 2 vs oracle) validates the pipeline only; it is not
a real-world effectiveness claim. Retrain on logged app sessions
(`docs/DATA_MODEL.md`) before any deployment claim.

## Important limitations

The current dataset is **synthetic**. It validates the pipeline, preprocessing
and training code only. Its labels are not verified human wellbeing states, so
results from it must not be reported as real-world accuracy, and the resulting
model does not diagnose stress or any medical/psychological condition.
