#pragma once
/*
 * MindMitra ESP32-S3 firmware - MAX30102 FIFO helpers (pure integer math)
 * ========================================================================
 *
 * Background (SparkFun MAX3010x library 1.1.2):
 *   The library drains the sensor FIFO into a 4-deep internal ring
 *   (`MAX30105.h`: `#define STORAGE_SIZE 4`) and its `available()` returns
 *   `(head - tail) % 4`.  When the sensor FIFO is polled at 25 Hz while it
 *   fills at 100 Hz, ~4 samples are consumed per `check()`, so `head`
 *   advances by 4 and `available()` returns 0 even though new data was just
 *   read.  `readIr()` then sees "no samples" and the row is silently
 *   dropped.  Reading the sensor FIFO directly (see max30102_sensor.cpp)
 *   avoids that ring entirely.
 *
 * This header holds only the pointer/decode arithmetic, with no Arduino or
 * I2C dependency, so the same logic can be unit-tested on the host and the
 * constants can be guarded by compile-time `static_assert`.
 *
 * Register reference (MAX30102 datasheet):
 *   FIFO_WR_PTR 0x04 (5-bit), OVF_COUNTER 0x05 (5-bit),
 *   FIFO_RD_PTR 0x06 (5-bit), FIFO_DATA 0x07 (auto-incrementing).
 * FIFO depth is 32 samples; each sample is 18 bits per active LED channel.
 */

#include <stdint.h>

namespace mm_fifo {

// FIFO write/read pointers and the overflow counter are 5-bit (0..31).
static constexpr uint8_t kPointerMask = 0x1F;
static constexpr int kDepth = 32;

// Samples are 18-bit; the two unused most-significant bits must be masked.
static constexpr uint32_t kSampleMask = 0x3FFFFUL;

// Red + IR mode: two active LED channels, three big-endian bytes each.
// The FIFO stores the Red channel first, then IR (SparkFun check() order).
static constexpr int kBytesPerSample = 6;
static constexpr int kIrByteOffset = 3;

// FIFO_DATA is drained with I2C burst reads.  The ESP32 Arduino Wire RX
// buffer defaults to 128 bytes (I2C_BUFFER_LENGTH), so a single transaction
// must never request more than that.  120 bytes = 20 whole samples leaves a
// safety margin and keeps every transaction a whole number of samples; a
// deeper backlog (up to 31 samples) is drained with a second burst.
static constexpr int kMaxBurstBytes = 120;
static constexpr int kMaxBurstSamples = kMaxBurstBytes / kBytesPerSample;

// Mask a raw pointer/overflow register value down to its 5 valid bits.
constexpr uint8_t pointer(uint8_t raw) { return (uint8_t)(raw & kPointerMask); }

// Number of unread samples between the write and read pointers, correct
// across the 5-bit rollover (result 0..31).
constexpr int sampleCount(uint8_t write_raw, uint8_t read_raw) {
  return (int)((uint8_t)(pointer(write_raw) - pointer(read_raw)) & kPointerMask);
}

// Decode one 18-bit sample from three big-endian bytes.
constexpr uint32_t decode18(uint8_t high, uint8_t mid, uint8_t low) {
  return ((((uint32_t)high << 16) | ((uint32_t)mid << 8) | (uint32_t)low) &
          kSampleMask);
}

// Decode one 18-bit sample from a 3-byte big-endian buffer.
constexpr uint32_t decode18(const uint8_t* bytes) {
  return decode18(bytes[0], bytes[1], bytes[2]);
}

// Decode the IR channel from one 6-byte Red+IR FIFO sample.
constexpr uint32_t decodeIr(const uint8_t* sample) {
  return decode18(sample[kIrByteOffset], sample[kIrByteOffset + 1],
                  sample[kIrByteOffset + 2]);
}

// Add a 5-bit overflow-counter reading to a running total.
constexpr uint32_t accumulateOverflow(uint32_t total, uint8_t overflow_raw) {
  return total + (uint32_t)pointer(overflow_raw);
}

// Whole samples contained in `bytes` clocked-out bytes.  Any trailing partial
// sample is ignored: it was not fully read, so the sensor's read pointer has
// not advanced past it and the next transaction re-reads it from the start.
constexpr int completeSamples(int bytes) {
  return bytes > 0 ? bytes / kBytesPerSample : 0;
}

// Bytes to request when `remaining_samples` are still unread: capped at the
// per-transaction burst limit and always a whole number of samples.
constexpr int burstBytes(int remaining_samples) {
  if (remaining_samples <= 0) {
    return 0;
  }
  const int samples = remaining_samples < kMaxBurstSamples
                          ? remaining_samples
                          : kMaxBurstSamples;
  return samples * kBytesPerSample;
}

}  // namespace mm_fifo

// Compile-time guards: these fail the ESP32 build if the arithmetic or the
// constants ever drift from the assumptions above.
static_assert(mm_fifo::sampleCount(0x04, 0x00) == 4, "4 samples buffered");
static_assert(mm_fifo::sampleCount(0x02, 0x1E) == 4, "count wraps 5-bit");
static_assert(mm_fifo::sampleCount(0x00, 0x00) == 0, "empty FIFO is zero");
static_assert(mm_fifo::sampleCount(0x1F, 0x1F) == 0, "equal pointers empty");
static_assert(mm_fifo::sampleCount(0x00, 0x01) == 31, "full ring wraps");
static_assert(mm_fifo::decode18((uint8_t)0x03, (uint8_t)0xFF, (uint8_t)0xFF) ==
                  0x3FFFF,
              "18-bit mask");
static_assert(mm_fifo::decode18((uint8_t)0x04, (uint8_t)0x00, (uint8_t)0x00) ==
                  0x00000,
              "unused MSBs masked off");
static_assert(mm_fifo::kMaxBurstBytes <= 128, "burst must fit the Wire RX buffer");
static_assert(mm_fifo::kMaxBurstBytes % mm_fifo::kBytesPerSample == 0,
              "burst must be a whole number of samples");
static_assert(mm_fifo::burstBytes(0) == 0, "nothing to drain");
static_assert(mm_fifo::burstBytes(4) == 24, "one burst for a shallow backlog");
static_assert(mm_fifo::burstBytes(31) == mm_fifo::kMaxBurstBytes,
              "deep backlog capped at the burst limit");
static_assert(mm_fifo::completeSamples(5) == 0, "partial sample is not complete");
static_assert(mm_fifo::completeSamples(6) == 1, "one whole sample");
static_assert(mm_fifo::completeSamples(11) == 1, "trailing partial ignored");
static_assert(mm_fifo::completeSamples(mm_fifo::kMaxBurstBytes) ==
                  mm_fifo::kMaxBurstSamples,
              "burst holds kMaxBurstSamples whole samples");
