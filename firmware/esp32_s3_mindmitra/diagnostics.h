#pragma once
/*
 * MindMitra ESP32-S3 firmware - diagnostics channel
 * =================================================
 *
 * Every line the firmware prints that is NOT a data record is prefixed
 * with '#'.  The host parser (app/sensors/parser.py) treats any line
 * starting with '#' as SKIPPED, so diagnostics can share the data serial
 * port without ever being mistaken for a data row.  This is the
 * documented diagnostics protocol (docs/DATA_CONTRACT.md).
 *
 * Never print a bare message without the '#' prefix: an unprefixed line
 * with the wrong number of fields could look like malformed data.
 */

#include "Arduino.h"

namespace mm_diag {

inline void info(const char* msg) {
  Serial.print(F("# info "));
  Serial.println(msg);
}

inline void warn(const char* msg) {
  Serial.print(F("# warn "));
  Serial.println(msg);
}

inline void error(const char* msg) {
  Serial.print(F("# error "));
  Serial.println(msg);
}

// A single key=value diagnostic (e.g. firmware version, sensor status).
inline void kv(const char* key, const char* value) {
  Serial.print(F("# "));
  Serial.print(key);
  Serial.print('=');
  Serial.println(value);
}

}  // namespace mm_diag
