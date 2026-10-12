# Safety, Privacy, and Ethics

## Wellbeing support, not diagnosis

MindMitra is a student wellbeing-support prototype, not a medical diagnostic or treatment device. It does **not** detect whether a student is stressed and does **not** classify students into stress categories. The student explicitly selects what they need help with. Heart rate and GSR can change due to exercise, movement, excitement, temperature, caffeine, hydration, electrode contact, and many other factors; a physiological change is never evidence that an activity caused a wellbeing improvement.

- Do not label a student as stressed, anxious, or unwell based on one sensor or a single threshold.
- Keep subjective wellbeing feedback distinct from sensor-based measurements, and never present one as the other.
- Do not use the prototype for grading, discipline, diagnosis, or high-stakes decisions about students.

## Data minimization

- Use anonymous or pseudonymous participant IDs.
- Collect only data needed for the stated prototype/evaluation.
- Avoid names, contact details, location tracking, or unrelated device information.
- Keep data local during the prototype unless a change is approved and documented.
- Define retention and deletion practices before collecting participant data.
- Obtain appropriate consent/assent and institutional/guardian approvals for student studies as applicable.
- Raw sensor data is preserved separately from derived features and outcomes, subject to consent and retention rules.

## Hardware safety

- Verify every sensor output is within the ESP32-S3 input voltage limits; ESP32 GPIOs are not 5 V tolerant.
- Disconnect USB power before changing wiring.
- Confirm GSR analog output range before connecting it to an ADC pin.
- Do not use exposed electrodes on damaged or irritated skin; stop if discomfort occurs.
- Do not attach an unvalidated battery/charger or vibration motor directly without appropriate circuitry.

## Software safeguards

- Mark poor-quality and missing data clearly; exclude or flag invalid sensor windows.
- Do not display fabricated defaults as sensor readings, and do not substitute zero for missing data.
- Use a neutral fallback when signal quality is inadequate rather than making a physiological claim.
- Make activities optional and provide clear instructions to stop if uncomfortable.
- Record the recommendation method and response method so outcomes are auditable.

## Escalation guidance for reported distress

MindMitra is not equipped to handle crises. Safeguards:

- If a student reports serious distress, self-harm, or a mental-health emergency, the prototype must **not** attempt to advise or diagnose; it should direct them to a trained human (their institution's counselling/health service or a local emergency/crisis line).
- Feedback fields that indicate distress should be treated as a prompt to escalate, not as a target to optimize; do not feed crisis disclosures into activity ranking.
- Surface escalation guidance in the UI/instructions before any wellbeing activity is offered.
- Avoid storing unnecessary crisis detail; route the student to human support and record only what is required and consented.

## Scientific reporting

Report methods, limitations, sample size, missing data, and alternative explanations. Distinguish observed physiological change from subjective wellbeing and from causal effectiveness.
