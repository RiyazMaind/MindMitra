# Sensor Data Contract

## Current ESP32 CSV stream

The current combined firmware emits 11 comma-separated fields in this order:

| Field | Type | Meaning | Unit / note |
|---|---|---|---|
| `time_ms` | integer | Milliseconds since ESP32 boot | Not a wall-clock timestamp |
| `ir` | integer | MAX30102 infrared sample | Raw sensor units |
| `bpm` | float | Firmware beat-derived estimate | BPM; may be `0` when no recent valid beat is detected |
| `gsr_adc` | integer | ESP32 ADC reading | 12-bit configured ADC, nominally 0–4095; not conductance units |
| `ax` | float | X acceleration | m/s² under provisional scaling |
| `ay` | float | Y acceleration | m/s² under provisional scaling |
| `az` | float | Z acceleration | m/s² under provisional scaling |
| `gx` | float | X angular velocity | rad/s under provisional scaling |
| `gy` | float | Y angular velocity | rad/s under provisional scaling |
| `gz` | float | Z angular velocity | rad/s under provisional scaling |
| `accel_magnitude` | float | Vector magnitude of acceleration | m/s² under provisional scaling |

Example:

```csv
time_ms,ir,bpm,gsr_adc,ax,ay,az,gx,gy,gz,accel_magnitude
32640,118213,69.4,501,-0.40,-4.11,9.24,0.071,0.143,-0.044,10.13
```

## Important current caveats

- `time_ms` resets when the ESP32 reboots. The laptop collector should add a host-side receive timestamp and session ID.
- The motion module is labelled MPU-6050, but `WHO_AM_I` returns `0x70`. Direct-register values currently use MPU6050-compatible register assumptions and provisional scale factors. Do not treat motion units as fully validated until the exact chip/configuration is confirmed.
- `gsr_adc` is a raw ADC count, not calibrated skin conductance. Record electrode placement and module configuration with each session.
- `bpm` is a firmware estimate and requires validation against a reference/manual pulse count.
- A missing/unreadable sensor should be represented explicitly by a quality flag or blank/null field in stored data; do not silently substitute zero for missing data.

## Ingestion requirements

- Ignore startup/debug text that is not a valid data row, but count and log skipped lines.
- Validate exactly 11 fields for the current firmware version.
- Reject non-finite values for fields expected to be numeric, or store them as null with a quality flag.
- Preserve raw input and parser errors for troubleshooting.
- Add `session_id`, `received_at_utc` (or an explicitly documented local timestamp), firmware version, and device configuration in the host-side record.
- Version the contract before changing field order or meaning.
