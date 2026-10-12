#pragma once
/*
 * MindMitra ESP32-S3 firmware - MAX30102 PPG front-end
 * ====================================================
 *
 * Thin wrapper over the SparkFun MAX3010x library.  It reads GENUINE IR
 * samples from the sensor FIFO; it does not synthesise or interpolate
 * samples.  The raw IR value is emitted unchanged (18-bit count).
 *
 * Heart-rate estimation is NOT done here (see bpm_estimator.h); the PPG
 * samples are real but any BPM derived from them is an unvalidated
 * estimate.
 */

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

  // Number of FIFO samples currently available (may be 0).
  int available();

  // Drain up to MAX30102_FIFO_DRAIN_MAX FIFO samples and return their
  // average as a genuine IR count.  Returns false when no sample was
  // available at call time (the caller should skip, not emit a value).
  bool readIr(uint32_t& ir_out);

  // Short human-readable state for diagnostics ("ok"/"FAIL").
  const char* status() const { return ok_ ? "ok" : "FAIL"; }

 private:
  MAX30105 sensor_;
  bool ok_ = false;
};
