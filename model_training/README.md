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

- [x] Phase 1 — Project setup
- [ ] Phases 2–9 — see `roadmap.md`

## Important limitations

The current dataset is **synthetic**. It validates the pipeline, preprocessing
and training code only. Its labels are not verified human wellbeing states, so
results from it must not be reported as real-world accuracy, and the resulting
model does not diagnose stress or any medical/psychological condition.
