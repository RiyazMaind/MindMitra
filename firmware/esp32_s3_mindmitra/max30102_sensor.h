#pragma once
/*
 * MindMitra ESP32-S3 firmware - MAX30102 PPG front-end
 * ====================================================
 *
 * Thin wrapper over the SparkFun MAX3010x library.  It reads GENUINE IR
 * samples straight from the sensor FIFO (registers via direct I2C); it does
 * not synthesise or interpolate samples.  The raw IR value is emitted
 * unchanged (18-bit count).
 *
 * Why the library's own FIFO path is not used:
 *   SparkFun 1.1.2 stores drained samples in a 4-deep ring (`STORAGE_SIZE`)
 *   and `available()` returns `(head - tail) % 4`.  Polling the 100 Hz
 *   sensor FIFO at 25 Hz reads ~4 samples per call, which aliases to 0, so
 *   the library reports "no new data" and samples are silently dropped.
 *   This driver reads the FIFO pointers and FIFO_DATA directly instead.
 *
 * Heart-rate estimation is NOT done here (see bpm_estimator.h); the PPG
 * samples are real but any BPM derived from them is an unvalidated
 * estimate.
 */

#include <stdint.h>

#include "Arduino.h"
#include "MAX30105.h"

// Snapshot of the sensor registers that explain an acquisition stop, for
// diagnostics only (never used to drive samples).  `mode_config`/`led*_amp`
// going to zero is how a reset or lost configuration shows up (LED dark);
// the FIFO pointers show whether the sensor is still producing samples.
struct Max30102Registers {
  uint8_t mode_config;  // 0x09: LED mode / shutdown
  uint8_t fifo_config;  // 0x08: averaging / rollover / almost-full
  uint8_t led1_amp;     // 0x0C: Red LED pulse amplitude
  uint8_t led2_amp;     // 0x0D: IR LED pulse amplitude
  uint8_t fifo_wr_ptr;  // 0x04
  uint8_t fifo_rd_ptr;  // 0x06
  uint8_t ovf_counter;  // 0x05
  uint8_t int_status1;  // 0x00: A_FULL(0x80) / PPG_RDY(0x40) / ALC_OVF(0x20)
  uint8_t int_status2;  // 0x01: bit0 PWR_RDY -> set after a brownout reset
};

class Max30102Sensor {
 public:
 public:
  // Initialise the sensor.  Returns true when the part responded and was
  // configured; false when it is missing or failed.  Safe to call again
  // to retry a failed initialisation.
  bool begin();

  // True once a successful begin() has happened.
  bool present() const { return ok_; }

  // Number of fresh FIFO samples seen by the most recent readIr() call
  // (0 when the FIFO was empty).  Reported for diagnostics only.
  int available() const { return last_fresh_; }

  // Drain every sample currently in the sensor FIFO (single burst I2C read,
  // chunked only to respect the Wire RX buffer) and return the newest genuine
  // IR count.  Returns false when no sample was available at call time or the
  // bus glitched (the caller should skip, not emit a value).  A transient
  // failure does NOT disable the sensor: partial bursts keep the samples they
  // did read and the rest is retried on the next call.  Only after
  // MAX30102_READ_ERROR_LIMIT consecutive wholly-failed reads is the sensor
  // marked not-present so the retry logic can re-initialise it.  A run of
  // MAX30102_STALL_LIMIT consecutive empty polls (the sensor stopped
  // sampling while still answering on I2C) likewise marks it not-present so
  // the retry logic can re-initialise it.
  bool readIr(uint32_t& ir_out);

  // Total FIFO samples reported lost to overflow since boot.
  uint32_t lostSamples() const { return lost_; }

  // Read the config/FIFO/interrupt registers for the diagnostics channel.
  // Use only when reporting a stall or a re-init, never on the sampling hot
  // path.  int_status2 bit0 (PWR_RDY) is set by the MAX30102 after a brownout
  // reset, which clears the config and turns the LEDs off - the exact stall
  // signature this driver recovers from.
  void readRegisters(Max30102Registers& out);

  // Total failed I2C transactions since boot (cumulative across re-inits).
  uint32_t i2cErrors() const { return i2c_errors_; }

  // Short human-readable state for diagnostics ("ok"/"FAIL").
  const char* status() const { return ok_ ? "ok" : "FAIL"; }

 private:
  // One I2C register read that returns false (and counts the error) instead
  // of silently yielding a stale byte.
  bool readReg(uint8_t reg, uint8_t& out);

  MAX30105 sensor_;
  bool ok_ = false;
  int last_fresh_ = 0;
  uint32_t lost_ = 0;
  uint32_t i2c_errors_ = 0;
  uint16_t error_streak_ = 0;
  uint16_t stall_ticks_ = 0;
};
