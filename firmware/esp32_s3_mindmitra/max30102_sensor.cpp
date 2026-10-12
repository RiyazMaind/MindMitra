/*
 * MindMitra ESP32-S3 firmware - MAX30102 PPG front-end
 * ====================================================
 * See max30102_sensor.h for why the SparkFun library's ring path is unused.
 *
 * The sensor FIFO is drained with I2C burst reads of FIFO_DATA (register
 * 0x07), which auto-increments the FIFO read pointer as whole samples are
 * clocked out.  A single burst is normally enough; if the 5-bit pointers show
 * a deeper backlog than the Wire RX buffer can hold in one transaction the
 * drain is split into bursts that are each a whole number of samples.
 */

#include "max30102_sensor.h"

#include <Wire.h>

#include "config.h"
#include "diagnostics.h"
#include "max30102_fifo.h"

namespace {

// MAX30102 FIFO registers (the SparkFun library keeps its own private
// copies in its .cpp, so the ones read here are named locally).
constexpr uint8_t REG_INT_STATUS_1 = 0x00;
constexpr uint8_t REG_INT_STATUS_2 = 0x01;
constexpr uint8_t REG_FIFO_WR_PTR = 0x04;
constexpr uint8_t REG_OVF_COUNTER = 0x05;
constexpr uint8_t REG_FIFO_RD_PTR = 0x06;
constexpr uint8_t REG_FIFO_DATA = 0x07;
constexpr uint8_t REG_FIFO_CONFIG = 0x08;
constexpr uint8_t REG_MODE_CONFIG = 0x09;
constexpr uint8_t REG_LED1_PULSEAMP = 0x0C;
constexpr uint8_t REG_LED2_PULSEAMP = 0x0D;

// Read up to `length` bytes from FIFO_DATA in one I2C transaction.  Returns
// the number of bytes actually clocked out (>= 0), or -1 if the transaction
// could not be completed at all.  A short count (< length) is NOT an error:
// it just means fewer whole samples were waiting than requested, so the caller
// decodes what it received and re-reads the remainder next call.
int readFifoBurst(uint8_t* buffer, uint8_t length) {
  Wire.beginTransmission(MAX30102_I2C_ADDR);
  Wire.write(REG_FIFO_DATA);
  if (Wire.endTransmission(false) != 0) {
    return -1;
  }
  const uint8_t got =
      (uint8_t)Wire.requestFrom((uint8_t)MAX30102_I2C_ADDR, length);
  for (uint8_t i = 0; i < got; ++i) {
    buffer[i] = (uint8_t)Wire.read();
  }
  return (int)got;
}

}  // namespace

// One explicit 8-bit register read.  Unlike the library helper this reports
// (and counts) a failed transaction instead of silently returning a stale
// value, which is what lets a stall be told apart from a live sensor.
bool Max30102Sensor::readReg(uint8_t reg, uint8_t& out) {
  Wire.beginTransmission(MAX30102_I2C_ADDR);
  Wire.write(reg);
  if (Wire.endTransmission(false) != 0) {
    ++i2c_errors_;
    return false;
  }
  if (Wire.requestFrom((uint8_t)MAX30102_I2C_ADDR, (uint8_t)1) != 1) {
    ++i2c_errors_;
    return false;
  }
  out = (uint8_t)Wire.read();
  return true;
}

bool Max30102Sensor::begin() {
  if (!sensor_.begin(Wire, I2C_CLOCK_HZ, MAX30102_I2C_ADDR)) {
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
  error_streak_ = 0;
  stall_ticks_ = 0;
  // i2c_errors_ is intentionally NOT reset: it is a cumulative health
  // counter across re-inits so a flapping bus stays visible.
  ok_ = true;
  return true;
}

void Max30102Sensor::readRegisters(Max30102Registers& out) {
  out.mode_config = 0;
  out.fifo_config = 0;
  out.led1_amp = 0;
  out.led2_amp = 0;
  out.fifo_wr_ptr = 0;
  out.fifo_rd_ptr = 0;
  out.ovf_counter = 0;
  out.int_status1 = 0;
  out.int_status2 = 0;
  readReg(REG_MODE_CONFIG, out.mode_config);
  readReg(REG_FIFO_CONFIG, out.fifo_config);
  readReg(REG_LED1_PULSEAMP, out.led1_amp);
  readReg(REG_LED2_PULSEAMP, out.led2_amp);
  readReg(REG_FIFO_WR_PTR, out.fifo_wr_ptr);
  readReg(REG_FIFO_RD_PTR, out.fifo_rd_ptr);
  readReg(REG_OVF_COUNTER, out.ovf_counter);
  readReg(REG_INT_STATUS_1, out.int_status1);
  readReg(REG_INT_STATUS_2, out.int_status2);
}

bool Max30102Sensor::readIr(uint32_t& ir_out) {
  if (!ok_) {
    return false;
  }

  // 5-bit write/read pointers; sampleCount handles the modulo-32 rollover.
  // Read them explicitly so an I2C failure is counted, not masked by a stale
  // library return value.
  uint8_t write_ptr = 0;
  uint8_t read_ptr = 0;
  readReg(REG_FIFO_WR_PTR, write_ptr);
  readReg(REG_FIFO_RD_PTR, read_ptr);
  int remaining = mm_fifo::sampleCount(write_ptr, read_ptr);
  last_fresh_ = remaining;

  uint8_t buffer[mm_fifo::kMaxBurstBytes];
  uint32_t newest = 0;
  bool got_any = false;
  bool io_error = false;

  // Drain every buffered sample, newest last.  Each iteration reads one burst
  // of whole samples; `remaining` never exceeds kDepth (31), so at most two
  // bursts are needed, but the loop also handles partial/short bursts.
  while (remaining > 0) {
    const uint8_t want = (uint8_t)mm_fifo::burstBytes(remaining);
    const int got = readFifoBurst(buffer, want);
    if (got <= 0) {
      // Nothing came back though the pointers said data was waiting: a
      // bus-level failure.  Keep whatever we already decoded this tick.
      if (!got_any) {
        io_error = true;
        ++i2c_errors_;
      }
      break;
    }

    const int decoded = mm_fifo::completeSamples(got);
    if (decoded <= 0) {
      // Fewer than 6 bytes (an incomplete sample): the read pointer has not
      // advanced past it, so the sample is still in the FIFO and is re-read
      // next call.  This is a short read, not a device failure.
      break;
    }

    newest = mm_fifo::decodeIr(buffer + (decoded - 1) * mm_fifo::kBytesPerSample);
    got_any = true;
    remaining -= decoded;

    if (decoded < (int)want / mm_fifo::kBytesPerSample) {
      // Short burst: the sensor ran out of data mid-transaction.  The partial
      // sample (if any) is left in the FIFO; re-read the rest next call.
      break;
    }
  }

  if (!got_any) {
    // No sample produced this poll.  A wholly-failed burst is a bus error:
    // a short run of those drops out fast so the retry logic re-inits a dead
    // bus.
    if (io_error) {
      ++error_streak_;
      if (error_streak_ >= MAX30102_READ_ERROR_LIMIT) {
        error_streak_ = 0;
        ok_ = false;  // bus is dead: let the retry logic re-initialise it
      }
    } else {
      error_streak_ = 0;
    }
    // Independently, EVERY poll that yields no sample counts toward the
    // silent-stall timeout.  This catches a sensor that keeps answering I2C
    // but stops sampling (lost config / LED dark) and a persistent sub-sample
    // short read - neither is a bus error, yet both previously left ok_ true,
    // streaming stuck on, and no row ever emitted again.
    if (++stall_ticks_ >= MAX30102_STALL_LIMIT) {
      stall_ticks_ = 0;
      ok_ = false;  // stalled: let the retry logic re-initialise the sensor
    }
    return false;
  }
  error_streak_ = 0;
  stall_ticks_ = 0;

  // If the FIFO overflowed since the last read, count the lost samples and
  // clear the 5-bit counter so subsequent reads report new losses only.  A
  // failure to read/clear the counter must not drop the sample we just
  // decoded, so its result is best-effort.
  uint8_t overflow = 0;
  readReg(REG_OVF_COUNTER, overflow);
  if ((overflow & mm_fifo::kPointerMask) != 0) {
    lost_ = mm_fifo::accumulateOverflow(lost_, overflow);
    sensor_.writeRegister8(MAX30102_I2C_ADDR, REG_OVF_COUNTER, 0);
  }

  ir_out = newest;
  return true;
}
