# Recommendation and Personalization

MindMitra recommends a short wellbeing activity chosen by the **student's own stated need**, guides the activity, records the physiological response and subjective feedback *separately*, and improves future rankings from accumulated individual history.

MindMitra does **not** detect stress, classify students into stress categories, or infer a need from physiology. The student explicitly selects what they need help with.

## Inputs: needs, time, and context

- **Student-selected need** — one of the configurable `app.config.NEEDS` values (relaxation, focus, restless, tiredness, break). Add or rename needs in config.
- **Available time** — the student's time budget in seconds.
- **Preferences / accessibility** — optional activity ids or categories the student prefers.
- **Activity suitability** — which needs an activity suits, and its duration range.
- **History** — accumulated outcomes for this student, when available.

## Activity catalogue

Activities live in `app.config.ACTIVITIES` and are exposed through `app.activities.ActivityCatalog`. Each activity declares an id, name, category (`app.config.ACTIVITY_CATEGORIES`), the needs it suits, a duration range, guidance text, safety notes, and an accessibility note. The catalogue can be extended without changing recommendation or scoring code.

```python
from app.activities import default_catalog

catalog = default_catalog()
catalog.for_need("relaxation", available_time_seconds=180)
```

Examples from the project scope: paced/box breathing, brief meditation, gentle stretching, short yoga, standing, hydration (user-confirmed, not sensor-detected), a screen break, and a short walk when appropriate.

## Phase A — rule-based recommendation (implemented)

`app.recommendation.RecommendationEngine` filters the catalogue to activities that suit the need and fit the available time, then scores each candidate:

| Component | Meaning |
|---|---|
| `need_fit` | The activity suits the selected need. |
| `time_fit` | The suggested duration fits the available time. |
| `preference_fit` | The activity (or its category) matches stated preferences. |
| `history_fit` | Per-student personalization score, when enough history exists. |

Weights and the engine version live in `app.config.RECOMMENDATION` and are recorded with every recommendation. Ties break deterministically by activity id. The engine returns the chosen activity, runner-up alternatives, and a human-readable **reason**.

**Do not recommend from a physiological claim.** If sensor quality is poor, the recommendation still follows the student's selected need; the reason notes that the suggestion is based on the selected need rather than sensor readings. If no activity matches the need/time, the engine offers a neutral break instead of inventing a reason.

```python
from app.recommendation import RecommendationEngine, RecommendationRequest

result = RecommendationEngine().recommend(
    RecommendationRequest(student_id="student-1", need="focus",
                          available_time_seconds=120)
)
```

## Response analysis (implemented)

`app.response.analyze_response` compares a pre-activity window and a comparable post-activity window. It produces two **separate** outcomes:

- **Subjective** — whether the activity helped and/or a rating, plus notes. Stored as its own score; never inferred from sensors.
- **Physiological** — signed change features (`hr_median_delta`, `gsr_relative_change_delta`, `gsr_median_delta_adc`, `accel_magnitude_mean_delta`). A heuristic response score is reported **only** when both windows pass quality checks and neither is movement-contaminated; otherwise the physiological response is marked unreliable and the score is `None`.

A physiological change is an *observation*, not proof that the activity caused a wellbeing improvement; confounders include movement, time of day, caffeine, and contact quality. This is enforced by storing subjective and physiological outcomes in separate columns (`docs/DATA_MODEL.md`).

## Phase B — personalized scoring (implemented, lightweight)

`app.personalization.PersonalizationProfile` keeps a per-student history keyed by `(activity_id, need)`. For each pair it accumulates:

- number of sessions and completions,
- subjective outcomes (mean, count),
- reliable physiological outcomes (mean, count).

Ranking adjustment rules:

- **Reliable signals only.** A physiological score counts only when `physiological_reliable` is true. Missing feedback is not treated as a zero.
- **Shrink toward a neutral prior.** `personalized_score = (n · observed + k · prior) / (n + k)`, where `k = prior_weight` acts as pseudo-observations. This prevents a single strong session from dominating.
- **Minimum observations.** Until `min_observations` outcomes exist for a pair, `personalized_score` returns `None` and the rule-based recommendation stands alone.
- **Need-aware.** The same activity is scored separately for each need.

When any candidate has history, the engine switches to the personalized engine version and the recommendation reason notes that past sessions support it. Because every candidate gets the history term (defaulting to the neutral prior), scores remain comparable.

## How a student's activity profile updates after a valid session

1. Pre-activity feature window is captured and quality-checked.
2. A recommendation is logged (activity, score, reason, method, quality status).
3. The student completes (or skips) the guided activity; duration and completion are recorded.
4. A comparable post-activity window is captured.
5. `analyze_response` computes subjective and physiological outcomes separately.
6. `Database.log_response` stores the response and writes a `personalization_updates` row recording which signals were observed.
7. On the next recommendation, the engine rebuilds the profile (via `Database.load_profile`) and applies the shrunk scores.

A session with no feedback and unreliable sensor windows contributes no score observation, so it cannot distort rankings.

## Phase C — Model 2 helpfulness predictor (implemented on synthetic data)

`app.advisor` + `model_training/train_model2.py` implement a **helpfulness
predictor**: given the Model 1 sensor-pattern category (NORMAL / MEDIUM /
NOT_NORMAL), the student-selected need, a candidate activity, and this
student's own shrunk history, it predicts expected helpfulness in [0, 1].
The engine blends it into the rule-based score, capped by
`MODEL2["blend_weight"]`:

```
final = (1 - w) * rules_score + w * predicted_helpfulness,   w = blend_weight
```

Policy constraints (all enforced by tests):

- **The need stays primary.** Model 2 only re-ranks candidates that already
  pass the need/time filters; it can never introduce or smuggle back an
  activity (exclusions, suitability and time bounds are decided before it
  runs).
- **The state is context, never a diagnosis.** A sensor-pattern label alone
  never drives a recommendation; without a state, with an unknown label,
  below the confidence floor (`MODEL2["min_state_confidence"]`), or with a
  missing artifact, behaviour is exactly Phase A/B.
- **Explainable and recorded.** The method (`rules-model2blend-v1`), the
  state context, and the `helpfulness_fit` score component are recorded with
  every recommendation (schema migration 2 adds `state_label` /
  `state_confidence` to sessions and `state_label` to recommendations).
- **History is personal and leak-free.** History features come from this
  student's earlier sessions keyed by (activity, state) and (activity, need),
  shrunk toward a neutral prior like Phase B; missing feedback never counts
  as a zero.
- **Train = serve.** The feature schema lives in `app/advisor/features.py`
  and is used by both the trainer and the engine; the artifact stores its
  schema and `HelpfulnessPredictor.load` refuses a mismatch.

Enabling it (artifacts live in `model_training/artifacts`):

```python
service = DashboardService.with_advisor(db)   # loads Model 1 + Model 2
# or explicitly:
estimator, predictor = load_default_advisor()
DashboardService(db, state_estimator=estimator, model2=predictor)
```

**Data honesty.** The current training set is *simulated* by
`model_training/generate_interactions_dataset.py` from a documented hidden
ground truth (a category × state benefit table plus per-student affinities).
The offline policy report (rules-only vs history-only vs Model 2 vs the
simulator's oracle) validates the pipeline only; it is **not** a real-world
effectiveness claim. The first real deployment step is to retrain on logged
app sessions (`docs/DATA_MODEL.md`) and re-run the same evaluation.

## Learning roadmap

1. Rules and transparent scoring (Phase A). *Implemented.*
2. Per-student historical averages with shrinkage and minimum sample counts (Phase B). *Implemented.*
3. Offline evaluation against a non-personalized baseline. *Implemented (synthetic full-information simulator; see Phase C).*
4. Only after adequate data: a model or contextual bandit, with safeguards and a documented evaluation plan. *Phase C implemented on synthetic data; retrain on logged sessions before deployment.*

Never claim that a physiological change proves an activity caused a wellbeing improvement.
