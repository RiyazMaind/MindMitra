/*
 * MindMitra ESP32-S3 firmware
 * ============================
 *
 * Streams one combined CSV record per sample over USB serial at 115200
 * baud and over Bluetooth Low Energy, in the exact 11-field order defined
 * by docs/DATA_CONTRACT.md and app/sensors/contract.py:
 *
 *   time_ms,ir,bpm,gsr_adc,ax,ay,az,gx,gy,gz,accel_magnitude
 *
 * Design rules:
 *   - Only genuine sensor values are emitted.  Missing motion data is
 *     emitted as `nan` (the host stores it as null with a quality flag),
 *     never as zeros.
 *   - The two integer fields (ir, gsr_adc) have no null representation in
 *     the current contract, so data rows are only emitted while the
 *     MAX30102 is available.  GSR is a plain ADC pin and is always
 *     readable; rail values are flagged by the host quality layer.
 *   - Every non-data line is prefixed with '#', which the host parser
 *     treats as a skipped/diagnostic line.  No bare debug text is printed
 *     that could be mistaken for a data row.
 *   - Sensors are initialised and reported independently; failed sensors
 *     are retried and are never faked.
 *
 * Build/flash/wiring: see firmware/esp32_s3_mindmitra/README.md.
 * UNVALIDATED: bpm is a heuristic estimate, and GSR/motion units are not
 * calibrated.  Physical hardware testing is still required.
 */

#include <math.h>
#include <string.h>

#include <Wire.h>

#include "config.h"
#include "diagnostics.h"
#include "link.h"
#include "max30102_sensor.h"
#include "mpu6050_sensor.h"
#include "gsr_sensor.h"
#include "bpm_estimator.h"

namespace {

Max30102Sensor g_ppg;
Mpu6050Sensor g_motion;
GsrSensor g_gsr;
BpmEstimator g_bpm;

uint32_t g_next_sample_ms = 0;
uint32_t g_next_retry_ms = 0;
uint32_t g_next_diag_ms = 0;
bool g_streaming = false;
bool g_header_sent = false;

// Diagnostics counters (printed as '#'-prefixed, parser-skipped lines).
uint32_t g_loop_count = 0;
uint32_t g_rows_emitted = 0;
uint32_t g_next_hb_ms = 0;
uint32_t g_hb_loops = 0;
uint32_t g_hb_rows = 0;
uint32_t g_ppg_reinits = 0;      // successful MAX30102 re-inits since boot
uint32_t g_next_reg_dump_ms = 0; // throttle for the while-stalled register dump

// Format a float for the CSV, using the literal `nan` for non-finite
// values so the host parser can store them as null + quality flag.
void fmt_float(char* out, size_t n, float value, uint8_t digits) {
  if (isnan(value) || isinf(value)) {
    strncpy(out, "nan", n);
    if (n > 0) {
      out[n - 1] = '\0';
    }
    return;
  }
  dtostrf(value, 0, digits, out);
}

void emit_identity() {
  mm_link_printf("# firmware=%s contract=%s device=%s baud=%u sample_hz=%u\n",
                 MINDMITRA_FIRMWARE_VERSION, MINDMITRA_CONTRACT_VERSION,
                 MINDMITRA_DEVICE_NAME, (unsigned)SERIAL_BAUD,
                 (unsigned)SAMPLE_RATE_HZ);
}

void emit_sensor_status() {
  mm_link_printf("# sensor max30102=%s mpu6050=%s whoami=0x%02X gsr=ok\n",
                 g_ppg.status(), g_motion.status(),
                 (unsigned)g_motion.whoAmI());
}

// Dump the MAX30102 config/FIFO/interrupt registers.  Called at boot, on
// every retry, after a recovery, and once a second while a stall is in
// progress.  mode=0x03/red,ir>0 is a healthy Red+IR config; mode=0x00 with
// red=ir=0 means the sensor lost its configuration (LED dark).  int2 bit0
// (PWR_RDY) set confirms the sensor reset itself (brownout); i2c_err shows
// whether the bus itself is failing.
void emit_ppg_registers() {
  Max30102Registers r;
  g_ppg.readRegisters(r);
  mm_link_printf(
      "# max30102 regs mode=0x%02X fifocfg=0x%02X red=0x%02X ir=0x%02X "
      "wr=%u rd=%u ovf=%u int1=0x%02X int2=0x%02X i2c_err=%lu lost=%lu "
      "reinits=%lu\n",
      (unsigned)r.mode_config, (unsigned)r.fifo_config, (unsigned)r.led1_amp,
      (unsigned)r.led2_amp, (unsigned)r.fifo_wr_ptr, (unsigned)r.fifo_rd_ptr,
      (unsigned)r.ovf_counter, (unsigned)r.int_status1, (unsigned)r.int_status2,
      (unsigned long)g_ppg.i2cErrors(), (unsigned long)g_ppg.lostSamples(),
      (unsigned long)g_ppg_reinits);
}

// The contract cannot express a missing integer field, so the PPG must be
// available before any data row is emitted.
bool required_ready() {
  return g_ppg.present();
}

void retry_failed_sensors() {
  if (!g_ppg.present()) {
    mm_diag::warn("retrying max30102 init");
    emit_ppg_registers();  // failed state: confirms whether the LED config was lost
    if (g_ppg.begin()) {
      ++g_ppg_reinits;
      mm_diag::info("max30102 recovered");
      emit_ppg_registers();  // restored state after softReset + setup()
      emit_sensor_status();
    }
  }
  if (!g_motion.present()) {
    mm_diag::warn("retrying mpu6050 init");
    if (g_motion.begin()) {
      mm_diag::info("mpu6050 recovered");
      emit_sensor_status();
    }
  }
}

// Emit one contract row from the newest genuine IR sample and feed that
// sample to the BPM estimator.  readIr() drains the whole sensor FIFO
// (direct read; see max30102_sensor.cpp) and returns the newest sample.
// The sensor FIFO runs at MAX30102_SAMPLE_RATE (100 Hz) while rows are
// emitted at SAMPLE_RATE_HZ (25 Hz), so intermediate samples are decimated
// by design: the estimator is fed exactly one genuine sample per emit tick,
// matching its documented 25 Hz cadence (bpm_estimator.h).  No averaging is
// applied, so the pulsatile component is preserved.
void emit_sample(uint32_t now) {
  uint32_t ir = 0;
  if (!g_ppg.readIr(ir)) {
    // FIFO empty this tick: skip the row rather than invent a value.
    return;
  }

  const int gsr_adc = g_gsr.read();

  float ax = NAN, ay = NAN, az = NAN;
  float gx = NAN, gy = NAN, gz = NAN;
  float magnitude = NAN;
  // On failure the floats stay NAN and are emitted as `nan`.
  g_motion.read(ax, ay, az, gx, gy, gz, magnitude);

  const float bpm = g_bpm.update(ir, now);

  if (!g_header_sent) {
    mm_link_println(MINDMITRA_CSV_HEADER);
    g_header_sent = true;
  }

  char bpm_s[16], ax_s[16], ay_s[16], az_s[16];
  char gx_s[16], gy_s[16], gz_s[16], mag_s[16];
  fmt_float(bpm_s, sizeof(bpm_s), bpm, 1);
  fmt_float(ax_s, sizeof(ax_s), ax, 3);
  fmt_float(ay_s, sizeof(ay_s), ay, 3);
  fmt_float(az_s, sizeof(az_s), az, 3);
  fmt_float(gx_s, sizeof(gx_s), gx, 3);
  fmt_float(gy_s, sizeof(gy_s), gy, 3);
  fmt_float(gz_s, sizeof(gz_s), gz, 3);
  fmt_float(mag_s, sizeof(mag_s), magnitude, 3);

  char row[192];
  snprintf(row, sizeof(row), "%lu,%lu,%s,%d,%s,%s,%s,%s,%s,%s,%s",
           (unsigned long)now, (unsigned long)ir, bpm_s, gsr_adc,
           ax_s, ay_s, az_s, gx_s, gy_s, gz_s, mag_s);
  mm_link_println(row);
  ++g_rows_emitted;
}

}  // namespace

void setup() {
  Serial.begin(SERIAL_BAUD);
  // USB CDC write blocks when nobody is reading the COM port. That stalls
  // the 25 Hz loop and starves the Bluetooth stream. Drop USB bytes instead.
  Serial.setTxTimeoutMs(0);
  delay(300);  // let USB CDC enumerate before the first diagnostics
  mm_link_begin();

  mm_diag::info("boot");
  emit_identity();

  Wire.begin(I2C_SDA_PIN, I2C_SCL_PIN, I2C_CLOCK_HZ);
  g_gsr.begin();

  const bool ppg_ok = g_ppg.begin();
  const bool motion_ok = g_motion.begin();
  emit_sensor_status();
  emit_ppg_registers();  // boot baseline to compare against after a stall

  if (!ppg_ok) {
    mm_diag::error("max30102 init failed: no data rows until it recovers");
  }
  if (!motion_ok) {
    mm_diag::warn("mpu6050 init failed: motion fields will be nan");
  }

  const uint32_t now = millis();
  g_next_sample_ms = now;
  g_next_retry_ms = now + SENSOR_RETRY_INTERVAL_MS;
  g_next_diag_ms = now + DIAGNOSTIC_INTERVAL_MS;
  g_next_hb_ms = now + 1000;
  g_next_reg_dump_ms = now + DIAGNOSTIC_INTERVAL_MS;
}

void loop() {
  const uint32_t now = millis();
  ++g_loop_count;
  mm_link_poll();

  if ((int32_t)(now - g_next_hb_ms) >= 0) {
    g_next_hb_ms = now + 1000;
    const uint32_t dloops = g_loop_count - g_hb_loops;
    g_hb_loops = g_loop_count;
    const uint32_t drows = g_rows_emitted - g_hb_rows;
    g_hb_rows = g_rows_emitted;
    mm_link_printf("# hb loops/s=%lu rows/s=%lu avail=%d amp=%.1f beats=%lu streaming=%d\n",
                  (unsigned long)dloops, (unsigned long)drows,
                  g_ppg.available(), (double)g_bpm.amplitude(),
                  (unsigned long)g_bpm.beats(), g_streaming ? 1 : 0);
  }

  // While the PPG is nominally present but the most recent poll found the
  // FIFO empty, dump its registers once a second.  This makes a stall visible
  // immediately instead of waiting up to SENSOR_RETRY_INTERVAL_MS for the
  // re-init path (and it is silent when the sensor is healthily streaming).
  if (g_ppg.present() && g_ppg.available() == 0 &&
      (int32_t)(now - g_next_reg_dump_ms) >= 0) {
    g_next_reg_dump_ms = now + DIAGNOSTIC_INTERVAL_MS;
    emit_ppg_registers();
  }

  if ((int32_t)(now - g_next_retry_ms) >= 0) {
    g_next_retry_ms = now + SENSOR_RETRY_INTERVAL_MS;
    retry_failed_sensors();
  }

  if (required_ready()) {
    if (!g_streaming) {
      g_streaming = true;
      g_header_sent = false;  // header precedes the next data row
      mm_diag::info("streaming started");
      g_next_sample_ms = now;
    }
    if ((int32_t)(now - g_next_sample_ms) >= 0) {
      g_next_sample_ms += SAMPLE_INTERVAL_MS;
      if ((int32_t)(now - g_next_sample_ms) >= 0) {
        g_next_sample_ms = now + SAMPLE_INTERVAL_MS;  // catch up
      }
      emit_sample(now);
    }
  } else {
    if (g_streaming) {
      g_streaming = false;
      g_header_sent = false;
      mm_diag::warn("streaming paused: max30102 unavailable");
    }
    if ((int32_t)(now - g_next_diag_ms) >= 0) {
      g_next_diag_ms = now + DIAGNOSTIC_INTERVAL_MS;
      mm_diag::warn("waiting for required sensors");
    }
  }
}
