# Recommendation Engine — Rules First

## Purpose

Select a practical, short wellbeing activity using data quality, estimated physiological arousal, available time, context, and previous individual responses. The system must explain why an activity was selected.

## Do not recommend from bad data

If sensor quality is insufficient, baseline is missing, or motion artifacts make the current window unreliable:

- Return `INSUFFICIENT_DATA` for the physiological estimate.
- Do not claim that the student is stressed.
- Offer a neutral, optional action such as choosing a break or checking sensor contact.

## Initial state engine

Begin with simple, documented rules based on personal-baseline deviations and quality checks. Do not hard-code universal BPM or GSR thresholds as stress labels. State thresholds must be configurable and evaluated with real data.

## Activity catalogue (proposed)

Each activity should have an ID, category, instructions, expected duration, context suitability, accessibility/safety notes, and whether user confirmation is required.

Examples from the project scope:

- paced breathing
- gentle stretching or standing
- short yoga movement
- brief meditation or quiet pause
- hydration reminder (user-confirmed, not sensor-detected)
- screen break
- short walk when appropriate

## Scoring approach

For eligible activities, a transparent score can combine:

- fit to current non-clinical state estimate
- available-time fit
- context fit (e.g. sitting duration or screen session)
- historical response quality for this individual
- variety and recent frequency
- safety/accessibility constraints

Weights and response definitions must be versioned. Start with no personalization history and progressively incorporate history only when there are enough quality observations.

## Closed-loop response

1. Capture a valid pre-activity feature window.
2. Show the activity and its duration/instructions.
3. Record whether the student starts and completes it.
4. Capture a post-activity window under comparable quality conditions.
5. Calculate a documented response score from validated features.
6. Store both windows, context, activity, quality, and score version.
7. Update the activity's estimated effectiveness only after enough observations.

## Learning roadmap

1. Rules and transparent scoring.
2. Per-person historical averages with uncertainty and minimum sample requirements.
3. Offline evaluation against a non-personalized baseline.
4. Only after adequate data: investigate a model or contextual bandit, with safeguards and a clear evaluation plan.

Never claim that a physiological change proves an activity caused a wellbeing improvement; it is an observed response that may have confounders.
