# Synthetic Model 2 interaction dataset (SYNTHETIC)

> **SYNTHETIC DATA.** Every row is simulated by
> `generate_interactions_dataset.py` from the documented **ground truth** in that
> script (state-category benefit table + per-student affinities +
> noise).  These files validate the Model 2 training pipeline and the
> offline policy evaluation ONLY.  They are not recordings of real
> people, and metrics computed on them are not real-world
> effectiveness claims.  Replace with logged app sessions (see
> docs/DATA_MODEL.md) before any deployment claim.

## Files

| File | Rows | Meaning |
|---|---|---|
| `mindmitra_activity_interactions.csv` | 1440 | Logged feedback: one row per simulated session (chosen activity only) |
| `mindmitra_activity_interactions_fullinfo.csv` | 10260 | Full information: every fitting candidate's outcome per session, for offline evaluation only |

## Provenance

- generator: `generate_interactions_dataset.py`
- seed: 42
- students: 60 x 24 sessions
- logged sha256: `73220c722261d61b2d89c57666e9dfae85ba5da4b551cb599c298ff74b5ccd61`
- fullinfo sha256: `65c43be496207199b74de50edf9295b6e0e94b9a75659ef8648714334d2ae40a`

## Simulated distributions (logged file)

- state share: {'MEDIUM': 0.3576, 'NOT_NORMAL': 0.3306, 'NORMAL': 0.3118}
- need share: {'relaxation': 0.2764, 'break': 0.2271, 'restless': 0.1743, 'focus': 0.1653, 'tiredness': 0.1569}
- mean subjective score: 0.6307
- completion rate: 0.8021

## Ground truth (summary)

`latent = clip01(0.55 + category_state_bonus + student_affinity + noise)`;
see the module docstring of `generate_interactions_dataset.py` for the exact rule.
