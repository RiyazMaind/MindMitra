# Safety, Privacy, and Ethics

## Wellbeing, not diagnosis

MindMitra is a student wellbeing prototype, not a medical diagnostic or treatment device. Heart rate and GSR can change due to exercise, movement, excitement, temperature, caffeine, hydration, electrode contact, and many other factors. Do not label a student as stressed, anxious, or unwell based on one sensor or a single threshold.

## Data minimization

- Use anonymous or pseudonymous participant IDs.
- Collect only data needed for the stated prototype/evaluation.
- Avoid names, contact details, location tracking, or unrelated device information.
- Keep data local during the prototype unless a change is approved and documented.
- Define retention and deletion practices before collecting participant data.
- Obtain appropriate consent/assent and institutional/guardian approvals for student studies as applicable.

## Hardware safety

- Verify every sensor output is within the ESP32-S3 input voltage limits; ESP32 GPIOs are not 5 V tolerant.
- Disconnect USB power before changing wiring.
- Confirm GSR analog output range before connecting it to an ADC pin.
- Do not use exposed electrodes on damaged or irritated skin; stop if discomfort occurs.
- Do not attach an unvalidated battery/charger or vibration motor directly without appropriate circuitry.

## Software safeguards

- Mark poor-quality and missing data clearly.
- Do not display fabricated defaults as sensor readings.
- Use a neutral fallback when signal quality is inadequate.
- Make activities optional and provide clear instructions to stop if uncomfortable.
- Do not use the prototype for grading, discipline, diagnosis, or high-stakes decisions about students.

## Scientific reporting

Report methods, limitations, sample size, missing data, and alternative explanations. Distinguish observed physiological change from subjective wellbeing and from causal effectiveness.
