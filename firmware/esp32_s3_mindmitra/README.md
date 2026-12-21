# MindMitra ESP32-S3 Firmware

Firmware for the MindMitra bench prototype. It reads a MAX30102 (PPG),
an MPU6050/MPU6500-compatible motion sensor, and a GSR/EDA analog module,
and streams one combined CSV record per sample over USB serial in the
format the existing Python ingestion pipeline expects
(`docs/DATA_CONTRACT.md`, `app/sensors/contract.py`).

> **Bench-verified on one ESP32-S3 (2026-10-26).** The firmware was built
> with arduino-cli 1.5.1 / esp32 core 3.3.12, flashed to COM6 (hash
> verified), and a live 180 s capture was consumed by `SerialCapture` with
> all three sensors initialised. Heart rate, GSR, and motion units are
> still **uncalibrated**; see *Verification status* for what remains open.

---

## 1. Serial record format (must match the host)

One line per sample, 11 comma-separated fields, fixed order:

```
time_ms,ir,bpm,gsr_adc,ax,ay,az,gx,gy,gz,accel_magnitude
```

| Field | Type | Source | Unit / note |
|---|---|---|---|
| `time_ms` | integer | `millis()` at sample | ms since boot; resets on reboot |
| `ir` | integer | MAX30102 IR FIFO | raw 18-bit count (0–262143) |
| `bpm` | float | firmware heuristic | unvalidated estimate; `0` when no beat |
| `gsr_adc` | integer | ADC on the GSR pin | raw 12-bit count (0–4095); **not** µS |
| `ax`,`ay`,`az` | float | motion sensor | m/s², **provisional** scale |
| `gx`,`gy`,`gz` | float | motion sensor | rad/s, **provisional** scale |
| `accel_magnitude` | float | derived | m/s², `sqrt(ax²+ay²+az²)` |

Example output:

```
# firmware=esp32-s3-mindmitra-0.1.0 contract=esp32-11field-v1 device=ESP32-S3 baud=115200 sample_hz=25
# sensor max30102=ok mpu6050=ok whoami=0x70 gsr=ok
time_ms,ir,bpm,gsr_adc,ax,ay,az,gx,gy,gz,accel_magnitude
40,118213,68.5,501,-0.400,-4.110,9.240,0.071,0.143,-0.044,10.130
80,118450,68.9,505,-0.380,-4.090,9.210,0.070,0.140,-0.045,10.100
```

Sampling: a fixed **25 Hz** cadence (configurable via `SAMPLE_RATE_HZ`),
scheduled non-blocking with `millis()`.

### Diagnostics channel

Diagnostics share the serial port but are **always `#`-prefixed**, e.g.:

```
# info boot
# warn mpu6050 init failed: motion fields will be nan
# error max30102 init failed: no data rows until it recovers
```

The host parser (`app/sensors/parser.py`) treats any line starting with
`#` as `SKIPPED`, and also skips the header and any comma-free line. The
firmware never prints unprefixed debug text, so it cannot corrupt the data
protocol. The ESP32 bootloader may print its own comma-free boot text
(`ESP-ROM:...`); the parser skips that too.

---

## 2. Wiring (verify for your board before connecting anything)

Both I²C sensors share one bus. Defaults in `config.h`:

| Signal | Default pin | Notes |
|---|---|---|
| MAX30102 `SDA` / `SCL` | GPIO8 / GPIO9 | shared I²C bus, 100 kHz |
| MPU6050 `SDA` / `SCL` | GPIO8 / GPIO9 | shared bus; `AD0`→GND ⇒ address `0x68` |
| GSR `AO` (analog out) | GPIO4 | **ADC1** input (see below) |
| Vibration motor driver | GPIO5 | HIGH pulses on `VIBRATE`; use a transistor, never the motor on the GPIO |
| MAX30102 / MPU6050 `VCC` | 3.3 V | check each breakout's regulator/voltage |
| all modules `GND` | GND | common ground required |

### GPIO and ADC verification (do not assume)

- **ADC1 only.** On the ESP32-S3, only **ADC1 (GPIO1–GPIO10)** is reliable
  for analog reads. ADC2 is shared with Wi-Fi. The GSR pin in `config.h`
  (`GPIO4`) is an ADC1 pin, but change it to match your wiring.
- **Avoid** GPIO19/GPIO20 (native USB D-/D+), GPIO43/GPIO44 (UART0
  TX/RX), GPIO0/GPIO45/GPIO46 (strapping), and any pin used by your
  module's flash/PSRAM. Check your specific dev-board schematic.
- **Voltage range.** The firmware sets 12-bit resolution and the widest
  attenuation (`ADC_11db`), giving roughly a 0–3.1 V input window. Confirm
  your GSR module's output stays within that window and within the board's
  3.3 V logic limit. If it can exceed 3.3 V, add a divider or level
  shifter. Never feed 5 V into a GPIO.
- The firmware does **not** assume any sensor calibration; it emits raw
  counts.

---

## 3. Build and flash

### Arduino IDE (primary toolchain)

1. Install **Arduino IDE 2.x**.
2. Add ESP32 support: *File → Preferences → Additional Board Manager
   URLs* → `https://espressif.github.io/arduino-esp32/package_esp32_index.json`,
   then *Boards Manager* → install **esp32 by Espressif Systems**.
3. Install the sensor library: *Library Manager* → **“SparkFun MAX3010x
   Pulse and Proximity Sensor Library”**.
4. Open `firmware/esp32_s3_mindmitra/esp32_s3_mindmitra.ino` (the whole
   folder with its `.h`/`.cpp` files must stay together).
5. *Tools → Board* → **ESP32S3 Dev Module**. Set:
   - **USB CDC On Boot: Enabled** (so `Serial` goes to the USB port),
   - Flash Size / PSRAM: match your module,
   - Upload Speed: `921600` (or lower if uploads are flaky).
6. Select the COM port and click **Upload**.

### PlatformIO (alternative)

```bash
cd firmware/esp32_s3_mindmitra
pio run -t upload
pio device monitor -b 115200
```

`platformio.ini` declares the board (`esp32-s3-devkitc-1`) and the
SparkFun library.

---

## 4. Behavior and sensor failure handling

- Each sensor is initialised and checked **independently**.
- **MAX30102 unavailable:** reported via `# error`/`# warn`; **no data
  rows** are emitted (the contract has no null for the integer `ir`
  field). The firmware retries every 5 s and resumes streaming when the
  PPG recovers.
- **MAX30102 stalled:** if the sensor keeps answering on I²C but stops
  producing samples — an empty FIFO (e.g. it loses its register
  configuration and the LED goes dark) **or** a run of short reads that
  never decode a whole sample — `readIr()` marks the sensor unavailable
  after `MAX30102_STALL_LIMIT` consecutive no-progress polls (≈1 s), so the
  same 5 s retry re-initialises it. A stall is reported by a
  `# max30102 regs …` line that is printed at boot, on every retry, after a
  recovery, and **once a second while a stall is in progress** (so it shows
  up without waiting for the retry). It carries mode / FIFO config / LED
  amplitudes / pointers / overflow, the interrupt status
  (`int1`, `int2` — `int2` bit 0 is `PWR_RDY`, set after a brownout reset),
  and `i2c_err` / `lost` / `reinits` counters, so a lost-configuration
  stall (LEDs `0x00`, `int2` PWR_RDY) can be told apart from a dead bus
  (`i2c_err` climbing).
- **Motion sensor unavailable:** reported; the six motion fields (and
  `accel_magnitude`) are emitted as `nan`, which the host stores as null
  with a `non_finite:*` quality flag. **Zeros are never substituted.**
- **GSR** is a plain ADC pin; it is always readable, so a disconnected
  module shows as a rail value (near 0 or 4095), which the host quality
  layer flags (`gsr_adc_rail_low` / `gsr_adc_rail_high`).
- No fabricated physiological values are ever streamed.

### Why motion reads `WHO_AM_I = 0x70`

The bench module returns `0x70` (MPU6500/MPU9250 family), not the classic
MPU6050 `0x68`. The accel/gyro register map is MPU6050-compatible, so the
driver uses that map with the power-on full scales the firmware programs
(±2 g, ±250 °/s). **Motion units remain provisional** until the exact chip
and scales are confirmed.

---

## 5. Capture a real sample (replace the fixture)

Once flashed, record real output and (optionally) replace the synthetic
fixture used by the tests:

```bash
python -m app.sensors.ingest --source serial --port COM5 --duration 30
# then copy the accepted rows to tests/fixtures/esp32_s3_mindmitra_sample.csv
```

Or use the dashboard (**Reading source → Real hardware**) which drives
`SerialCapture`.

---

## 6. Verification status

**Verified in software (this repository):**

- The exact header string in `config.h` is checked against
  `app/sensors/contract.py::HEADER_ROW` by
  `tests/test_firmware_output.py` (guards against field-order drift).
- The parser/ingestion path accepts representative firmware output
  (`tests/fixtures/esp32_s3_mindmitra_sample.csv`): valid rows, `#`
  diagnostics skipped, the header recognized, `nan` motion stored as null,
  and malformed/short rows rejected.
- `SerialCapture` consumes the same stream (test uses a fake serial port).

**Verified on one physical ESP32-S3 (2026-10-26, bench):**

- Flashed with arduino-cli 1.5.1 (`esp32:esp32:esp32s3:CDCOnBoot=cdc`,
  esp32 core 3.3.12); upload hash verified. Boot identity:
  `esp32-s3-mindmitra-0.1.0` / `esp32-11field-v1`, `WHO_AM_I = 0x70`.
- All three sensors initialised: MAX30102 `ok`, MPU6050 `ok`, GSR readable
  (plain ADC). Genuine MAX30102 IR and motion values were observed.
- `SerialCapture` consumed 125 readings in 5 s with 4 diagnostics skipped
  and no transport error.
- A 180 s ingestion run produced 4502 accepted rows, 0
  rejected/wrong-field/malformed rows, and one 576 ms device-time gap
  (~14 samples). Every row had 11 fields and parsed OK; the device header
  matched `HEADER_ROW` byte-for-byte.
- Real excerpt checked in as
  `tests/fixtures/esp32_s3_mindmitra_real_20261026.csv` (with a manifest)
  and enforced by `tests/test_firmware_output.py`.

**Still open (needs physical/reference work):**

- Validating `bpm` against a reference/manual pulse count (it is a
  heuristic; 33.3% of the bench capture reported no beat, and the nonzero
  estimates have not been compared with ground truth).
- GSR electrical range and baseline stability (raw ADC 0–1763 observed,
  but 29.1% rail-low and the baseline drifted upward across the capture).
- Confirming the exact motion chip model and full-scale factors; motion
  units remain provisional.
- Repeating this on more boards/wiring and in the dashboard UI.

Do **not** describe the sensor measurements as calibrated or validated
until the open items above are closed.
