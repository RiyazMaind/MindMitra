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
- Store empty *float* fields as null with a `missing:<field>` quality flag; never substitute zero. Empty *integer* fields (`time_ms`, `ir`, `gsr_adc`) have no null representation, so a row with one is malformed.
- Preserve raw input and parser errors for troubleshooting.
- Add `session_id`, `received_at_utc` (or an explicitly documented local timestamp), firmware version, and device configuration in the host-side record.
- Version the contract before changing field order or meaning.

## Format compatibility

The bench format that the original collector read is the same 11 fields in the
same order, at 115200 baud. Field order and names therefore did **not** change;
the parser was made tolerant of the only superficial difference seen in practice
(spaces after commas). Concretely:

- A header printed as `time_ms, ir, bpm, ...` is recognised as a header (not a
  malformed row); `parse_line` compares the stripped field names to `FIELDS`.
- Whitespace around data fields is stripped, so `40, 118213, 68.5, ...` parses.
- Integer fields accept integral decimals: the original collector parsed every
  field with `float()`, so its saved CSVs (and any firmware that printed
  `time_ms`/`ir`/`gsr_adc` as `40.0`) stay replayable. A non-integral value
  (`40.5`) is still malformed.
- `nan`/`inf` float fields become null with a `non_finite:*` flag, and empty
  float fields become null with a `missing:*` flag. Zeros are never invented.

These are parser-level guarantees, covered by
`tests/test_sensor_parser.py::TestSerialFormatCompatibility` and
`tests/test_firmware_output.py`. They are **not** evidence that the current
firmware has been run on physical hardware — see the verification note below.

## Consumers in the app

The device stream is parsed by `app.sensors.parser.parse_line` and consumed
directly by `SerialCapture` (`app/sensors/capture.py`) and the ingest CLI
(`app.sensors.ingest`). Both apply the same validation and stamp `session_id`,
`received_at_utc`, firmware version, and device. The dashboard's simulator path
maps synthetic signals onto this exact contract via `app.sensors.simulated`, so
the quality/feature layers are identical for simulator and real hardware.
Capture never substitutes zeros for missing/invalid readings — they are dropped
and counted, or stored as null with a quality flag.

## Firmware (ESP32-S3)

Reference firmware lives in `firmware/esp32_s3_mindmitra/` (Arduino IDE /
PlatformIO). It streams the 11-field row above at **115200 baud**, ~25 Hz,
with `time_ms = millis()` and these units:

- `ir`: genuine MAX30102 FIFO IR count (18-bit).
- `bpm`: an **unvalidated** heuristic estimate; `0` when no plausible beat.
- `gsr_adc`: raw 12-bit ADC count (0–4095); **not** calibrated conductance.
- `ax..az` (m/s²) and `gx..gz` (rad/s): MPU6050-compatible registers with
  **provisional** scales (`WHO_AM_I = 0x70`; identity/scale unconfirmed).
- `accel_magnitude`: `sqrt(ax²+ay²+az²)`.

### Diagnostics protocol

Non-data lines are **always `#`-prefixed** (e.g. `# warn ...`,
`# sensor max30102=FAIL`). The parser treats any `#` line as `SKIPPED`, so
diagnostics share the data port without corrupting the protocol. The firmware
never prints bare debug text. The ESP32 bootloader's own comma-free boot text is
also skipped.

### Missing sensors

- The integer fields `ir` and `gsr_adc` have no null representation in this
  contract version, so the firmware emits **no data rows** while the MAX30102 is
  unavailable (it retries and resumes). A disconnected GSR reads as an ADC rail
  and is flagged host-side.
- A failed motion sensor is reported, and its float fields are emitted as
  `nan` (stored as null with a `non_finite:*` quality flag) — never as zeros.

Contract version: `esp32-11field-v1` (see `app/sensors/contract.py`). Any change
to field order or meaning must bump this version.

## Serial port configuration

The default serial port is a configuration value (`app.config.ESP32["port"]`,
currently `COM6`, the bench port known to work with the reference firmware) used
by the ingest CLI and as the dashboard's manual-entry fallback. It is only a
default: the dashboard still lists detected ports and accepts a manually typed
port, and the baud rate is configurable (default `115200`).

## Parser verification vs hardware verification

Keep these separate when reporting status:

- **Parser / pipeline (software, verified in this repo):** header, `#`
  diagnostics, malformed/short rows, and `nan`/missing values are handled by
  `parse_line`, `SerialCapture`, and the collector, and covered by automated
  tests using representative firmware lines.
- **Hardware (verified on one ESP32-S3, 2026-10-26):** the firmware was
  flashed, all three sensors initialised, and a live 180 s stream was
  consumed through `SerialCapture`. The device header matched `HEADER_ROW`
  byte-for-byte, all 4502 accepted rows had 11 fields and parsed OK, and
  there were 0 rejected/wrong-field/malformed rows (one 576 ms device-time
  gap). A real excerpt is checked in as
  `tests/fixtures/esp32_s3_mindmitra_real_20261026.csv`.
  **Still open:** `bpm` is not validated against a reference pulse count,
  GSR contact/baseline was unstable, and motion scales remain provisional.
  Do not treat the numeric measurements as calibrated because the stream
  contract is verified.
