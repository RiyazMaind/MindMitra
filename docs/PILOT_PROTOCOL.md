# Consented pilot protocol

**Written: 2026-11-02.** This is Step 4 of [NEXT_STEPS.md](NEXT_STEPS.md). Collection has not started. The rules below are in force before the first participant session.

MindMitra is a wellbeing-support prototype ([SAFETY_PRIVACY.md](SAFETY_PRIVACY.md)). The student selects the need. A state label is a sensor-pattern category (`NORMAL`, `MEDIUM`, `NOT_NORMAL`) used as context when re-ranking activities that already fit that need. Heart-rate and GSR changes are recorded as observations. They are kept separate from the student's own report.

This document defines who takes part, how many sessions, what is stored, how long it is kept, and how someone leaves. It does not define whether Model 2 worked. That metric is Step 5, and it is written before anyone looks at pilot results or retrains.

## Who

- About **10** pseudonymous volunteers on the local prototype.
- The same students come back. Ten students with about 30 sessions each is the design. A few hundred one-off students would not serve personalization.
- The id is one the student chooses. It is stored as `students.student_id`. The database does not store names, contact details, location, student numbers, or device identifiers beyond the firmware/device strings already on a session.
- The shared placeholder id `student` is refused for a pilot session. One shared id would mix several people into one history.
- Institutional approval, and guardian assent where that institution requires it, is obtained before the first session. The approval reference stays in the operator's notes. It is not written into SQLite.

## How many sessions

- Target: **10 students × about 30 sessions each** (about 300 logged sessions).
- Step 4 is done when a few hundred sessions exist, each with a consent trail, and the coverage report below has been kept during collection.
- Someone may stop at any time. Do not replace them with a crowd of single sessions to keep the count up.
- A session that the student cancels is still a logged session when the service writes it. Coverage counts it, and it counts toward the totals only in the shares it actually has (often none).

## What one session records

Existing tables only. No new tables.

| What the protocol names | Where it is stored |
| --- | --- |
| Consent status | `students.consent_status` (`granted` or `withdrawn`) |
| Student-selected need, time budget, start | `sessions` |
| Sensor-pattern label and confidence, or their absence | `sessions.state_label`, `sessions.state_confidence` (NULL when no state was estimated) |
| Recommendation, reason, method, and the state it used | `recommendations` (`state_label` NULL when the state was not used) |
| Activity, completion, duration | `activity_responses` |
| Subjective report | `subjective_helped`, `subjective_rating`, `subjective_notes`, `subjective_score` |
| Physiological observation | `physiological_score`, `physiological_reliable`, `physiological_features_json` |
| Pre/post feature windows | `feature_windows` |
| Raw CSV, when one was written | file under `data/raw/`, linked from `sensor_recordings` |

A demo session that does not require consent is stored the same way and is **left out** of the pilot coverage report. Coverage includes a session only when that student's status is `granted` at the time of the report.

## Consent

Allowed values, enforced by `Database.set_consent`:

- `granted` — this id may take part. Set this before the first pilot session.
- `withdrawn` — this id has left. See withdrawal below.
- NULL — not in the pilot. Development and demo sessions stay in this state.

`DashboardService.start_session(..., consent_required=True)` logs a session only when the id is already `granted` and the capture source is a device capture. It refuses the shared placeholder id. It refuses the simulator **before** reading a window, and it writes no session row in that case.

The guided screen can record `granted` from the consent checkbox. When the sidebar source is **Serial (ESP32)**, a consented start pauses the live reader and reads the wrist device for the pre window, then again for the post window, and the live view resumes afterward. A simulator sidebar choice is a demo: the activity runs without a wrist sensor, and nothing is logged (no consent, no session, no window), even if the consent box is checked. A dry run of the serial path on the physical board is still required before the first participant.

## Withdrawal and erasure

Both are available in the guided screen ("Leave the pilot", and again on the session summary).

- **Withdraw** (`Database.withdraw_student`) deletes that id's sessions, responses, recommendations, feature windows, recording links, and the raw files named below. The student row stays, with `consent_status = withdrawn`, so the trail shows that they left and their session content does not. A later `granted` is a new agreement. Old sessions are not restored.
- **Erase** (`Database.reset_student_history`) does the same file and session deletion and also removes the student row.

Raw files deleted, and only these, from the raw-data directory (`data/raw`, or the directory passed as `raw_root`):

- `{session_id}.csv`
- `{session_id}.errors.csv`
- `{session_id}.manifest.json`
- a linked recording whose resolved path is a file **inside** that same directory

A path outside that directory is not deleted. Session ids that contain a slash are not used as filenames.

## Retention

Data stays on the machine running the prototype: `data/mindmitra.db` and `data/raw/`. It is not uploaded.

- Withdrawal or erasure deletes that id's sessions and raw files at that moment.
- Otherwise keep an id's data until **12 months after their last session**, then erase it with `reset_student_history`.
- The weekly coverage run is also the reminder to check who is `granted`, who is `withdrawn`, and who is due for that 12-month erasure.

## Weekly coverage

From the repository root, against the pilot database:

```bash
python -m app.pilot --db data/mindmitra.db
```

The report counts sessions of students whose status is `granted`:

- **Sessions per student**, including a consented id who has not started (their count is 0).
- **Subjective feedback:** the session has a response whose `subjective_score` is present. Notes alone, with no helped/rating score, do not count.
- **Reliable physiology:** the session has a response with `physiological_reliable = 1`.
- **Usable state:** `state_label` is one of `MODEL2["state_labels"]`, and `state_confidence` is either missing or at least `MODEL2["min_state_confidence"]` (0.4 today). That is the same rule the recommender uses before it will treat the label as context. A label below the floor is stored and is not counted as usable.
- Sessions are also split by the **ISO week** of `started_at`. A timestamp that does not parse stays in the totals and is reported as undated, so a bad clock cannot drop a session out of the count.

Shares use all granted sessions as the denominator, including sessions with no response. Withdrawn students contribute no sessions; they appear only as the withdrawn count. Students with NULL consent are omitted.

Run this weekly while collection is open and keep the text with the date. The numbers are coverage, not effectiveness.

## Each session, in order

1. Confirm the approval reference is already on file, and the student is using their own pseudonymous id.
2. Show the on-screen notice: if they are in serious distress, they stop and contact a person (their institution's counselling or health service, or a local emergency line). MindMitra does not advise on a crisis, and crisis details are not written into the notes.
3. Record consent as `granted` if it is not already.
4. The student selects how they feel. That choice is the need.
5. Capture the pre-activity window from the wrist device, recommend an activity, and log the method and the state context or its absence.
6. The activity is optional. They may stop if it is uncomfortable. Cancellation is logged as not completed.
7. They give their own feedback. Subjective fields and physiological fields stay separate.
8. They can export a CSV of their rows, withdraw, or erase the id.

## Before the first participant

- [ ] Approval reference written down outside the database.
- [x] The guided session's pilot start reads the wrist device when the sidebar source is Serial (ESP32). The live reader releases the port for each window and takes it back afterward. A simulator choice is a demo and stores nothing. *(Software path, 2026-11-02. Dry-run this once on the physical board before enrolling anyone.)*
- [ ] A trial id can export, withdraw, and erase, and `python -m app.pilot` shows the expected counts on a scratch database.
- [ ] The person running the session has read [SAFETY_PRIVACY.md](SAFETY_PRIVACY.md), including hardware disconnection and electrode-skin guidance.

## What this protocol does not decide

- The primary metric, the chronological split, the minimum coverage for retraining, and the margin that would justify shipping or turning off Model 2. Those are Step 5, written before Step 6.
- Sensor calibration that is still open (PPG against a counted pulse, GSR contact stability, motion-chip scales). A session can still be logged; quality flags and `physiological_reliable` say whether the window was usable.
- Any claim that a before/after sensor change means the activity helped.
