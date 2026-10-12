/*
 * MindMitra ESP32-S3 firmware - MAX30102 PPG front-end implementation.
 *
 * Uses the SparkFun MAX3010x library (MIT).  Wire must already be started
 * (see the main sketch).
 */

#include "max30102_sensor.h"

#include <Wire.h>

#include "config.h"
#include "diagnostics.h"

bool Max30102Sensor::begin() {
  // begin(wire, i2cSpeed, i2caddr) returns false if the part ID does not
  // match, i.e. the sensor is absent or not wired correctly.  The address
  // is the MAX30102/MAX30105 7-bit address (0x57) from config.h.
  if (!sensor_.begin(Wire, I2C_CLOCK_HZ, MAX30102_I2C_ADDR)) {
    ok_ = false;
    return false;
  }

  // Configure: modest LED power, no sensor-side averaging, Red+IR, 100 Hz
  // FIFO, 411 us pulse width, 4096 nA ADC range.
  sensor_.setup(MAX30102_LED_BRIGHTNESS, MAX30102_SAMPLE_AVERAGE,
                MAX30102_LED_MODE, MAX30102_SAMPLE_RATE,
                MAX30102_PULSE_WIDTH, MAX30102_ADC_RANGE);

  // Single non-blocking peek.  Unlike getIR()/getRed() (which poll for up
  // to 250 ms), check() just drains whatever the sensor has buffered.
  sensor_.check();
  if (sensor_.available() > 0 && sensor_.getFIFOIR() == 0) {
    // A first read of exactly 0 is not proof of failure (no finger
    // contact reads near 0), so this is a warning only, not a hard fail.
    mm_diag::warn("max30102: first sample is 0 (no contact or not ready)");
  }

  ok_ = true;
  return true;
}

int Max30102Sensor::available() {
  if (!ok_) {
    return 0;
  }
  return sensor_.available();
}

bool Max30102Sensor::readIr(uint32_t& ir_out) {
  if (!ok_) {
    return false;
  }

  // Pull any new samples from the sensor FIFO into the library's internal
  // buffer.  check() is non-blocking; available() is the number of
  // buffered samples not yet consumed; getFIFOIR() returns the oldest and
  // nextSample() advances past it.
  sensor_.check();
  int n = sensor_.available();
  if (n <= 0) {
    // FIFO empty right now - caller skips this output tick.
    return false;
  }
  if (n > MAX30102_FIFO_DRAIN_MAX) {
    n = MAX30102_FIFO_DRAIN_MAX;
  }

  uint64_t sum = 0;
  for (int i = 0; i < n; ++i) {
    sum += sensor_.getFIFOIR();  // genuine raw IR count from the FIFO
    sensor_.nextSample();
  }
  ir_out = (uint32_t)(sum / (uint64_t)n);
  return true;
}
