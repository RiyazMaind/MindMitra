#pragma once
/*
 * MindMitra ESP32-S3 firmware - motion sensor (MPU6050-compatible)
 * =================================================================
 *
 * Minimal direct-register driver for an MPU6050/MPU6500-compatible part
 * on I2C.  The bench module reports WHO_AM_I = 0x70, so this driver reads
 * the identity, reports it, and then uses the MPU6050-compatible
 * accel/gyro register map with PROVISIONAL scale factors.
 *
 * Units produced here (m/s^2, rad/s) are NOT validated physical units.
 * See docs/DATA_CONTRACT.md and docs/SENSOR_PROCESSING.md.
 */

#include "Arduino.h"

class Mpu6050Sensor {
 public:
  // Wake and configure the sensor.  Returns true when WHO_AM_I is a
  // plausible value and the device registers were written successfully.
  bool begin();

  bool present() const { return ok_; }
  uint8_t whoAmI() const { return who_; }
  const char* status() const { return ok_ ? "ok" : "FAIL"; }

  // Read one motion sample.  Returns false when the sensor is not
  // available or the I2C read failed; the caller must then emit "nan"
  // (never zeros).
  bool read(float& ax, float& ay, float& az,
            float& gx, float& gy, float& gz,
            float& accel_magnitude);

 private:
  bool writeReg(uint8_t reg, uint8_t value);
  bool readReg(uint8_t reg, uint8_t& value);
  bool readBytes(uint8_t reg, uint8_t* buffer, uint8_t length);

  bool ok_ = false;
  uint8_t who_ = 0;
};
