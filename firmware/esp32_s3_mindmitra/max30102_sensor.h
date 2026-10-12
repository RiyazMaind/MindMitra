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

class Max30102Sensor {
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

  // Drain every sample currently in the sensor FIFO and return the newest
  // genuine IR count.  Returns false when no sample was available at call
  // time (the caller should skip, not emit a value).  On an I2C failure the
  // sensor is marked not-present so the retry logic can re-initialise it.
  bool readIr(uint32_t& ir_out);

  // Total FIFO samples reported lost to overflow since boot.
  uint32_t lostSamples() const { return lost_; }

  // Short human-readable state for diagnostics ("ok"/"FAIL").
  const char* status() const { return ok_ ? "ok" : "FAIL"; }

 private:
  MAX30105 sensor_;
  bool ok_ = false;
  int last_fresh_ = 0;
  uint32_t lost_ = 0;
};
