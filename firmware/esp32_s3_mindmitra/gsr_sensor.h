#pragma once
/*
 * MindMitra ESP32-S3 firmware - GSR / EDA analog input
 * ====================================================
 *
 * Reads a raw 12-bit ADC count from the GSR module's analog output.  The
 * value is emitted unchanged; it is NOT calibrated skin conductance and
 * must not be reported in microsiemens without an empirical calibration.
 *
 * A disconnected or unpowered module typically reads at an ADC rail
 * (near 0 or near 4095); the host quality layer flags rail values.
 */

#include "Arduino.h"

class GsrSensor {
 public:
  // Configure ADC resolution and input attenuation.  Always succeeds on
  // a valid ADC pin; electrical validity is a wiring concern (documented
  // in firmware/README.md), not something firmware can detect.
  void begin();

  // Return the current raw ADC count (0..ADC_MAX_COUNT).
  int read();
};
