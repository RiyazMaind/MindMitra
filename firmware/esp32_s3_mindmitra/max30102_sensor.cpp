/*
 * MindMitra ESP32-S3 firmware - MAX30102 PPG front-end implementation.
 *
 * Uses the SparkFun MAX3010x library only for part-ID detection and
 * register setup.  The sensor FIFO is then read directly (see
 * max30102_fifo.h and the notes in max30102_sensor.h) so no samples are
 * lost to the library's 4-deep internal ring.  Wire must already be
 * started (see the main sketch).
 */

#include "max30102_sensor.h"

#include <Wire.h>

#include "config.h"
#include "diagnostics.h"
#include "max30102_fifo.h"

namespace {

// MAX30102 FIFO registers (the SparkFun library keeps its own private
// copies in its .cpp, so the ones read here are named locally).
constexpr uint8_t REG_FIFO_WR_PTR = 0x04;
constexpr uint8_t REG_OVF_COUNTER = 0x05;
constexpr uint8_t REG_FIFO_RD_PTR = 0x06;
constexpr uint8_t REG_FIFO_DATA = 0x07;

// Burst-read `length` bytes starting at FIFO_DATA.  The sensor advances its
// FIFO read pointer as complete sample bytes are clocked out.
bool readFifoBytes(uint8_t* buffer, uint8_t length) {
  Wire.beginTransmission(MAX30102_I2C_ADDR);
  Wire.write(REG_FIFO_DATA);
  if (Wire.endTransmission(false) != 0) {
    return false;
  }
  if (Wire.requestFrom((uint8_t)MAX30102_I2C_ADDR, length) != length) {
    return false;
  }
  for (uint8_t i = 0; i < length; ++i) {
    buffer[i] = (uint8_t)Wire.read();
  }
  return true;
}

}  // namespace

bool Max30102Sensor::begin() {
  // begin(wire, i2cSpeed, i2caddr) returns false if the part ID does not
  // match, i.e. the sensor is absent or not wired correctly.  The address
  // is the MAX30102/MAX30105 7-bit address (0x57) from config.h.
  if (!sensor_.begin(Wire, I2C_CLOCK_HZ, MAX30102_I2C_ADDR)) {
    ok_ = false;
    return false;
  }

  // Configure: modest LED power, no sensor-side averaging, Red+IR, 100 Hz
  // FIFO, 411 us pulse width, 4096 nA ADC range.  setup() also clears the
  // FIFO and enables rollover.
  sensor_.setup(MAX30102_LED_BRIGHTNESS, MAX30102_SAMPLE_AVERAGE,
                MAX30102_LED_MODE, MAX30102_SAMPLE_RATE,
                MAX30102_PULSE_WIDTH, MAX30102_ADC_RANGE);

  // From here on the FIFO is read directly; the library's ring-based
  // check()/available()/nextSample()/getIR() path is intentionally unused
  // so the two access methods never interleave.
  last_fresh_ = 0;
  lost_ = 0;
  ok_ = true;
  return true;
}

bool Max30102Sensor::readIr(uint32_t& ir_out) {
  if (!ok_) {
    return false;
  }

  // 5-bit write/read pointers; sampleCount handles the modulo-32 rollover.
  const uint8_t write_ptr = sensor_.getWritePointer();
  const uint8_t read_ptr = sensor_.getReadPointer();
  const int count = mm_fifo::sampleCount(write_ptr, read_ptr);
  last_fresh_ = count;
  if (count <= 0) {
    // FIFO empty at this instant - caller skips this output tick.
    return false;
  }

  uint32_t newest = 0;
  uint8_t sample[mm_fifo::kBytesPerSample];
  for (int i = 0; i < count; ++i) {
    if (!readFifoBytes(sample, (uint8_t)sizeof(sample))) {
      ok_ = false;  // bus error: drop out so the retry logic re-inits
      return false;
    }
    newest = mm_fifo::decodeIr(sample);  // genuine 18-bit IR count
  }

  // If the FIFO overflowed since the last read, count the lost samples and
  // clear the 5-bit counter so subsequent reads report new losses only.
  const uint8_t overflow = sensor_.readRegister8(MAX30102_I2C_ADDR, REG_OVF_COUNTER);
  if ((overflow & mm_fifo::kPointerMask) != 0) {
    lost_ = mm_fifo::accumulateOverflow(lost_, overflow);
    sensor_.writeRegister8(MAX30102_I2C_ADDR, REG_OVF_COUNTER, 0);
  }

  ir_out = newest;
  return true;
}
