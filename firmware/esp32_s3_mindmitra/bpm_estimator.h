#pragma once
/*
 * MindMitra ESP32-S3 firmware - BPM estimator
 * ============================================
 *
 * A small, transparent peak-detection heuristic over the raw MAX30102 IR
 * stream.  It exists so the `bpm` field is populated from GENUINE PPG
 * samples, but it is NOT a validated heart-rate algorithm:
 *
 *   - it has not been checked against a reference pulse count;
 *   - it is not robust to motion artefacts;
 *   - it returns 0 whenever it cannot see a plausible beat.
 *
 * Do not present its output as an accurate or medical heart rate
 * (docs/DATA_CONTRACT.md, docs/SENSOR_PROCESSING.md).
 */

#include "Arduino.h"

class BpmEstimator {
 public:
  // Feed one raw IR sample with its device timestamp (ms).  Returns the
  // current BPM estimate, or 0.0 when no valid beat is available.
  float update(uint32_t ir, uint32_t time_ms);

  // Most recent estimate (0.0 when unavailable).
  float bpm() const { return bpm_; }

  // Diagnostic read-outs (no effect on the estimate): the current pulsatile
  // envelope amplitude (peak-to-peak AC, same units as BPM_MIN_AMPLITUDE) and
  // the number of accepted beats since power-up.  Used by the '# hb' line to
  // distinguish "signal too small" from "no threshold crossings" on hardware.
  float amplitude() const { return amplitude_; }
  uint32_t beats() const { return beats_; }

 private:
  bool initialized_ = false;
  bool have_beat_ = false;
  bool above_threshold_ = false;

  float dc_ = 0.0f;
  float ac_min_ = 0.0f;
  float ac_max_ = 0.0f;
  float bpm_ = 0.0f;
  float amplitude_ = 0.0f;
  uint32_t beats_ = 0;

  uint32_t last_beat_ms_ = 0;
};
