/*
 * MindMitra ESP32-S3 firmware - BPM estimator implementation.
 *
 * Heuristic only (see bpm_estimator.h).  DC is tracked with an
 * exponential moving average; beats are rising threshold crossings of the
 * AC component; the estimate is an exponential average of plausible
 * inter-beat intervals and drops to 0 after a timeout.
 */

#include "bpm_estimator.h"

#include <math.h>

#include "config.h"

float BpmEstimator::update(uint32_t ir, uint32_t time_ms) {
  if (!initialized_) {
    dc_ = (float)ir;
    ac_min_ = 0.0f;
    ac_max_ = 0.0f;
    last_beat_ms_ = time_ms;
    initialized_ = true;
    return bpm_;
  }

  // DC removal (~4 s time constant at 25 Hz).
  dc_ = dc_ * 0.99f + (float)ir * 0.01f;
  const float ac = (float)ir - dc_;

  // Track the pulsatile envelope; decay toward 0 so it adapts to a
  // reduced signal (e.g. finger removed).
  ac_max_ = fmaxf(ac, ac_max_ * 0.99f);
  ac_min_ = fminf(ac, ac_min_ * 0.99f);
  const float amplitude = ac_max_ - ac_min_;
  amplitude_ = amplitude;

  if (amplitude < BPM_MIN_AMPLITUDE) {
    // Not enough pulsatile signal to look for beats.
    above_threshold_ = false;
    if (time_ms - last_beat_ms_ > BPM_BEAT_TIMEOUT_MS) {
      bpm_ = 0.0f;
      have_beat_ = false;
    }
    return bpm_;
  }

  const float threshold = (ac_max_ + ac_min_) * 0.5f;
  const bool above_now = ac > threshold;

  if (above_now && !above_threshold_) {
    // Rising crossing -> candidate beat.
    const uint32_t interval = time_ms - last_beat_ms_;
    if (have_beat_ && interval >= 300 && interval <= 3000) {
      const float instant = 60000.0f / (float)interval;
      if (instant >= BPM_MIN_VALID && instant <= BPM_MAX_VALID) {
        bpm_ = (bpm_ > 0.0f) ? (bpm_ * 0.7f + instant * 0.3f) : instant;
        ++beats_;
      }
    }
    last_beat_ms_ = time_ms;
    have_beat_ = true;
  }
  above_threshold_ = above_now;

  if (time_ms - last_beat_ms_ > BPM_BEAT_TIMEOUT_MS) {
    bpm_ = 0.0f;
  }
  return bpm_;
}
