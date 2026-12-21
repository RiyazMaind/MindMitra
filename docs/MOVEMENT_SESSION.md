# Movement Classification and Study-Session Timing

This document describes the implemented, tested movement classification
pipeline and the study-session break reminder built on it. It answers one
question precisely: **how does MindMitra distinguish "still studying" from
"got up and walked away" without confusing typing, wrist rotations, or
single acceleration spikes for walking?**

Status: implemented and unit-tested with simulated streams. All thresholds
are provisional engineering defaults, not validated biomechanics - see
[Calibration](#calibration-procedure-required-before-trusting-thresholds).

## What this system claims - and what it does not

- It classifies **motion only**, from the wrist accelerometer/gyroscope.
- `LOW_MOVEMENT` means *little dynamic acceleration in the recent window*.
  It is **not** proof that the student is sitting, and it is not a posture
  measurement; a wrist sensor cannot see body posture.
- `SUSTAINED_ACTIVITY` means *sustained dynamic acceleration consistent
  with bigger movements* (standing up, walking around). It is a motion
  state, not an exercise detector.
- Movement states are **never** inputs to stress or arousal scoring. They
  align with the existing motion-artifact path (`movement_contaminated`
  windows are excluded from response analysis), so movement cannot masquerade
  as a physiological response.
- No psychological state, need, or clinical condition is inferred from any
  of this.

## Components

| Piece | Module | Role |
| --- | --- | --- |
| Rolling-window classifier | `app/processing/movement.py` | Raw accel/gyro readings -> `LOW_MOVEMENT` / `BRIEF_MOVEMENT` / `SUSTAINED_ACTIVITY` / `UNKNOWN` + per-window features |
| Study-session timer | `app/dashboard/study_session.py` | Accumulates session time, fires one break reminder per interval |
| Live tracker | `app/dashboard/activity_tracker.py` | Composes classifier + timer + debounced step counter for the dashboard |
| Simulator scene | `app/sensors/simulator.py` (`typing`), `app/sensors/sources.py` | Seated-with-bursts demo scene exercising the whole path without hardware |
| Dashboard readout | `app/dashboard/app.py` | Banner: movement state, sensor status, session clock, reminder |

Configuration lives in `app.config.MOVEMENT` (and `ACTIVITY_TRACKING` for
the unchanged step counter). The dashboard banner derives the same reminder
threshold via `MINDMITRA_SEDENTARY_MINUTES` (minutes) so the UI and the
timer can never disagree.

## Algorithm

### 1. Gravity removal (per sample)

A time-constant-based exponential moving average tracks the gravity vector
from the accelerometer axes (scalar magnitude fallback when axes are
missing):

```
alpha(dt) = 1 - exp(-dt / gravity_time_constant)     # tau = 2.0 s
g        <- g + alpha * (a - g)
dyn      =  |a - g|                                  # dynamic acceleration
```

The gyro magnitude is kept as a second, independent evidence channel.
Missing or non-finite motion fields are rejected and counted
(`invalid_samples`); they are **never** treated as stillness. Gravity is
re-seeded from the first sample after any long gap.

### 2. Rolling windows

Samples are buffered in a `window_seconds` (30 s) rolling window. Every
`evaluation_step_seconds` (30 s - equal to the window, so windows are
disjoint) the window's features are computed:

- `dyn_mean`, `dyn_peak` - mean/peak dynamic acceleration (m/s²),
- `active_fraction` - share of samples with dyn >= `sample_active_threshold` (0.6),
- `gyro_fraction` - share of gyro samples >= `gyro_active_threshold` (0.5 rad/s),
- `coverage` - valid samples vs `window_seconds * expected_rate_hz`.

A window is classified:

- `UNKNOWN` when `samples < min_samples` or `coverage < min_coverage`
  (too little evidence to judge - the state holds, runs freeze),
- `ACTIVE` when **both** the intensity gate (`dyn_mean >=` 0.8) **and**
  the temporal-fraction gate (`active_fraction >=` 0.30) pass, **or**
  the gyro fraction gate (`gyro_fraction >=` 0.30) passes,
- `LOW` otherwise.

The two-key accel gate is deliberate: a constant low-level tremor fails
the fraction gate's companion intensity check only by margin, a few large
spikes fail the fraction gate, and a single huge sample (setting the
device down) fills at most one window slot - none of these can look like
sustained walking. Both gates must pass (AND), and gyro evidence can
classify on its own (rotation without large linear acceleration).

### 3. State machine (confirmation + hysteresis)

```
UNKNOWN --first LOW window--------------------------------------> LOW_MOVEMENT
LOW_MOVEMENT --1 ACTIVE window----------------------------------> BRIEF_MOVEMENT
BRIEF_MOVEMENT --confirm_windows (2) consecutive ACTIVE windows-> SUSTAINED_ACTIVITY
any active state --release_windows (2) consecutive LOW windows--> LOW_MOVEMENT
any --UNKNOWN window--> state and run counters hold
```

- Brief wrist spikes produce at most one ACTIVE window -> `BRIEF_MOVEMENT`,
  which does **not** reset the study-session timer.
- Entering `SUSTAINED_ACTIVITY` requires two consecutive ACTIVE windows,
  so a single 30 s window of movement cannot be mistaken for walking.
- Hysteresis (2 consecutive LOW windows to leave a state) prevents
  flapping at the threshold.

### 4. Data status and gaps

Independently of movement state, the stream has a freshness status:
`MISSING` (no valid sample yet), `OK`, or `STALE` (no sample for
`stale_after_seconds` = 5 s). A gap longer than the stale threshold
invalidates in-progress evidence: the sample buffer clears, runs reset,
state becomes `UNKNOWN`, and gravity re-seeds - the person may have moved
while the stream was down, so the classifier refuses to carry evidence
across the gap.

### 5. Study-session timer

`StudySession` consumes the states (via `ActivityTracker`):

- **Accumulates** while the effective state is `LOW_MOVEMENT` or
  `BRIEF_MOVEMENT` with fresh (`OK`) data - typing and wrist rotations
  never reset it.
- **Resets to a new interval** (timer 0, reminder re-armed, `interval_id`
  increments) only on the confirmed transition into `SUSTAINED_ACTIVITY`.
- **Holds** (neither accumulates nor resets) while data is `MISSING`,
  `STALE`, or `UNKNOWN`: the timer is credited only up to the last evidence
  timestamp, so a sensor outage is not counted as study time and is not
  counted as a break either.
- Fires a **break reminder once per interval** when the session reaches
  `break_reminder_seconds` (2 min while testing, later 1 hour;
  `MINDMITRA_SEDENTARY_MINUTES` override). The dashboard says
  "Sitting for a long time" and the wearable is asked to vibrate.
  Re-fires only after a new interval begins.

`posture_confirmed` is always `False`: this is a *study-session* timer.
The reminder log lines say so explicitly.

## Why the previous "stillness tracker" was replaced

The earlier tracker inferred stillness from per-sample magnitude
deviations (a motion debounce). Brief hand movements produced large
per-sample deviations and could reset the stillness clock, so a student
typing for 40 minutes could see their "time sitting" reset by a wrist
rotation. The rolling-window classifier fixes this by construction:
movement states are decided over multi-second windows with intensity +
fraction gates and consecutive-window confirmation, and the session timer
only resets on confirmed sustained activity. The step counter keeps its
own (unchanged) 1.5 s debounce; the two systems are independent.

## Configuration reference (`app.config.MOVEMENT`)

| Key | Default | Meaning |
| --- | --- | --- |
| `gravity_time_constant` | 2.0 s | EMA time constant for gravity tracking |
| `window_seconds` | 30.0 | Rolling window length |
| `evaluation_step_seconds` | 30.0 | Evaluation cadence (= window -> disjoint windows) |
| `expected_rate_hz` | 25.0 | Firmware sample rate for coverage math |
| `min_samples` | 10 | Minimum samples to judge a window |
| `min_coverage` | 0.5 | Minimum valid-sample coverage of a window |
| `sample_active_threshold` | 0.6 m/s² | Per-sample dynamic magnitude = active |
| `intensity_threshold` | 0.8 m/s² | Window mean dynamic magnitude gate |
| `active_fraction_min` | 0.30 | Minimum share of active samples per window |
| `gyro_active_threshold` | 0.5 rad/s | Per-sample gyro magnitude = active |
| `gyro_fraction_min` | 0.30 | Minimum share of active gyro samples |
| `confirm_windows` | 2 | Consecutive ACTIVE -> `SUSTAINED_ACTIVITY` |
| `release_windows` | 2 | Consecutive LOW -> leave current state |
| `stale_after_seconds` | 5.0 | Silence => `STALE`; also gap-evidence reset |
| `break_reminder_seconds` | 120.0 | Study time before the once-per-interval reminder (testing; later 3600) |

All thresholds are marked `CALIBRATE` in `app/config.py`.

## Testing

- `tests/test_movement_classifier.py` - state machine, hysteresis,
  threshold boundaries (inclusive `>=`), gap reset/recovery, stale/missing
  handling, gyro evidence, and the movement-artifact/stress alignment
  (walking windows are `movement_contaminated` and yield no
  physiological score; typing windows are not contaminated).
- `tests/test_study_session.py` - accumulate/hold/credit semantics,
  once-per-interval reminders with re-arm, posture honesty, logging.
- `tests/test_activity_tracker.py` - end-to-end: baseline/walking/typing
  simulator scenes, brief-movement no-reset, stale hold and resume,
  reminder lifecycle, step-counter regression coverage.

Run: `python -m pytest tests -q`

## Calibration procedure (required before trusting thresholds)

The defaults are informed by the simulator's motion scales and desk-hand
kinematics, **not** by recorded device data. Before relying on the states:

1. Record real wrist data with the actual device in at least four
   labeled scenarios: quiet sitting (incl. typing), typical hand
   gestures, standing/walking, and device-off-wrist handling.
2. Plot per-window `dyn_mean`, `active_fraction`, and `gyro_fraction`
   for the labeled windows; confirm quiet/typing windows sit below both
   gates and walking windows above, with margin on both sides.
3. Adjust `intensity_threshold` / `sample_active_threshold` /
   `active_fraction_min` (and gyro equivalents) to the observed
   separation; adjust `stale_after_seconds` to the device's real drop-out
   behavior, and `break_reminder_seconds` to the desired reminder policy.
4. Re-run the unit suite (test thresholds are intentionally independent
   of the production values) and repeat with the updated config.

Until step 1-3 have been done with real hardware, treat the dashboard
movement state and session timer as a **simulator-validated engineering
prototype**, not a measurement product. Motion scale factors themselves
remain provisional (`WHO_AM_I = 0x70`, see docs/DATA_CONTRACT.md), which
affects all absolute thresholds here.
