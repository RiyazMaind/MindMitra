#pragma once
/*
 * MindMitra ESP32-S3 firmware - configuration
 * ===========================================
 *
 * Every pin, rate, and identifier the firmware uses lives here so the
 * hardware mapping can be checked and changed in one place.  Nothing in
 * this file is a physiological constant or a calibration value.
 *
 * IMPORTANT - verify before flashing (docs/DATA_CONTRACT.md):
 *   - I2C pins and the GSR ADC pin must match YOUR board's wiring.
 *   - The ESP32-S3 analog inputs used for GSR must be on ADC1
 *     (ESP32-S3: GPIO1..GPIO10).  ADC2 is shared with Wi-Fi and is less
 *     reliable; do not use it for GSR.
 *   - Avoid GPIO19/GPIO20 (USB D-/D+), GPIO43/GPIO44 (UART0 TX/RX),
 *     GPIO0/GPIO45/GPIO46 (strapping) and any flash/PSRAM pins used by
 *     your module.
 *   - Confirm the GSR module output stays within the ADC input range and
 *     the board's 3.3 V limits before connecting it.
 */

// ── Identity (recorded by the host, not part of the CSV row) ──────────
#define MINDMITRA_FIRMWARE_VERSION "esp32-s3-mindmitra-0.2.0"
#define MINDMITRA_CONTRACT_VERSION "esp32-11field-v1"
#define MINDMITRA_DEVICE_NAME "ESP32-S3"

// The exact CSV header the firmware prints once before data rows.
// This MUST match app/sensors/contract.py::HEADER_ROW (a host-side test
// guards against drift: tests/test_firmware_output.py).
#define MINDMITRA_CSV_HEADER \
  "time_ms,ir,bpm,gsr_adc,ax,ay,az,gx,gy,gz,accel_magnitude"

// ── Serial ────────────────────────────────────────────────────────────
#define SERIAL_BAUD 115200

// ── BLE (Nordic UART). Same CSV lines as USB serial. ──────────────────
#define MINDMITRA_BLE_NAME "MindMitra"
#define MINDMITRA_BLE_SERVICE_UUID "6E400001-B5A3-F393-E0A9-E50E24DCCA9E"
#define MINDMITRA_BLE_RX_UUID "6E400002-B5A3-F393-E0A9-E50E24DCCA9E"
#define MINDMITRA_BLE_TX_UUID "6E400003-B5A3-F393-E0A9-E50E24DCCA9E"

// ── I2C bus (MAX30102 at 0x57, MPU6050/MPU6500-compatible at 0x68) ────
// Defaults follow the common ESP32-S3 Arduino Wire pins; change to match
// your board.  Both sensors share one bus.
#define I2C_SDA_PIN 8
#define I2C_SCL_PIN 9
// 100 kHz standard-mode: matches the verified standalone MAX30102 sketch.
// 400 kHz produced intermittent FIFO read failures on this bench wiring.
#define I2C_CLOCK_HZ 100000UL

// ── GSR / EDA analog input ────────────────────────────────────────────
// Must be an ADC1-capable pin (see header comment).  Raw 12-bit counts
// are emitted; they are NOT calibrated skin conductance.
#define GSR_ADC_PIN 4
#define GSR_ADC_ATTENUATION ADC_11db  // widest input range on ESP32-S3
#define ADC_RESOLUTION_BITS 12
#define ADC_MAX_COUNT 4095

// ── Sampling cadence ──────────────────────────────────────────────────
// Output is emitted on a fixed, non-blocking schedule.  Keep this in
// step with the host's expected sampling rate (dashboard default 25 Hz).
#define SAMPLE_RATE_HZ 25
#define SAMPLE_INTERVAL_MS (1000UL / SAMPLE_RATE_HZ)

// ── MAX30102 (SparkFun MAX3010x library) ──────────────────────────────
// 7-bit I2C address.  The MAX30102 shares the MAX30105 address and part
// ID, so this equals the SparkFun library's MAX30105_ADDRESS (0x57).
// Defined here (not I2C_ADDRESS, which the library does not provide) so
// the identifier stays in one place and does not clash with the library.
#define MAX30102_I2C_ADDR 0x57
#define MAX30102_LED_BRIGHTNESS 0x1F  // 0-255, keep modest for power/heat
#define MAX30102_SAMPLE_AVERAGE 1     // 1,2,4,8,16,32 (firmware decimates to SAMPLE_RATE_HZ)
#define MAX30102_LED_MODE 2           // 2 = Red + IR (no green on 30102)
#define MAX30102_SAMPLE_RATE 100      // effective FIFO rate (Hz)
#define MAX30102_PULSE_WIDTH 411      // 69,118,215,411 (us)
#define MAX30102_ADC_RANGE 4096       // 2048,4096,8192,16384 (nA full scale)
#define MAX30102_FIFO_DRAIN_MAX 16    // cap samples drained per output tick
// Consecutive wholly-failed FIFO reads before the sensor is treated as gone
// and re-initialised by the retry logic.  A single transient bus glitch must
// NOT disable the sensor, so this is deliberately > 1.
#define MAX30102_READ_ERROR_LIMIT 5
// Consecutive output polls that find the FIFO empty before the sensor is
// treated as stalled and re-initialised.  The FIFO fills at
// MAX30102_SAMPLE_RATE (100 Hz) while rows are emitted at SAMPLE_RATE_HZ
// (25 Hz), so a healthy sensor ALWAYS has ~4 fresh samples per poll and an
// empty poll means it has stopped sampling (e.g. it lost its register
// configuration and the LED went dark).  ~1 s at 25 Hz tolerates the FIFO
// refilling right after begin() without masking a real stall.
#define MAX30102_STALL_LIMIT SAMPLE_RATE_HZ

// ── MPU6050 / MPU6500-compatible motion sensor ────────────────────────
// The bench module reports WHO_AM_I = 0x70 (MPU6500/9250 family), not the
// classic MPU6050 0x68.  Accel/gyro registers are MPU6050-compatible, so
// this firmware uses the MPU6050 register map and PROVISIONAL scale
// factors (see docs/DATA_CONTRACT.md caveats).  Units are not validated.
#define MPU6050_I2C_ADDR 0x68
#define MPU6050_ACCEL_LSB_PER_G 16384.0f   // +/-2 g full scale
#define MPU6050_GYRO_LSB_PER_DPS 131.0f    // +/-250 deg/s full scale
#define GRAVITY_MS2 9.80665f

// ── BPM estimate (UNVALIDATED heuristic; see bpm_estimator.h) ─────────
#define BPM_MIN_VALID 30.0f
#define BPM_MAX_VALID 200.0f
#define BPM_BEAT_TIMEOUT_MS 5000UL   // no beat -> report 0
#define BPM_MIN_AMPLITUDE 50.0f      // IR AC amplitude needed to attempt beats

// ── Break-reminder vibration ──────────────────────────────────────────
// Drive a coin vibration motor through a transistor and flyback diode.
// Never connect the motor directly to the GPIO. GPIO5 is unused by the
// current MAX30102 / MPU / GSR wiring.
#define VIBRATE_PIN 5
#define VIBRATE_PULSE_MS 180
#define VIBRATE_GAP_MS 120
#define VIBRATE_PULSES 3
#define MINDMITRA_VIBRATE_COMMAND "VIBRATE"

// ── Behaviour / diagnostics ───────────────────────────────────────────
#define SENSOR_RETRY_INTERVAL_MS 5000UL  // re-init failed sensors
#define DIAGNOSTIC_INTERVAL_MS 1000UL    // "waiting" message throttle
