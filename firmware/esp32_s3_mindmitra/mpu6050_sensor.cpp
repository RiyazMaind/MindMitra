/*
 * MindMitra ESP32-S3 firmware - MPU6050-compatible motion sensor driver.
 *
 * Register map is MPU6050-compatible.  Scale factors are the power-on
 * defaults this driver explicitly programs (+/-2 g, +/-250 deg/s) and are
 * PROVISIONAL until the exact chip is confirmed.  Wire must already be
 * started.
 */

#include "mpu6050_sensor.h"

#include <Wire.h>

#include <math.h>

#include "config.h"
#include "diagnostics.h"

namespace {
// MPU6050-compatible register addresses.
constexpr uint8_t REG_SMPLRT_DIV = 0x19;
constexpr uint8_t REG_CONFIG = 0x1A;
constexpr uint8_t REG_GYRO_CONFIG = 0x1B;
constexpr uint8_t REG_ACCEL_CONFIG = 0x1C;
constexpr uint8_t REG_ACCEL_XOUT_H = 0x3B;
constexpr uint8_t REG_PWR_MGMT_1 = 0x6B;
constexpr uint8_t REG_WHO_AM_I = 0x75;

// Named to avoid the DEG_TO_RAD macro defined by the Arduino core.
constexpr float MM_DEG_TO_RAD = 0.017453292519943295f;

// Identities known to share the MPU6050 register map.  0x68 = MPU6050,
// 0x70/0x71/0x73 = MPU6500/MPU9250 family.  Unknown values are reported
// but still attempted (register map may still be compatible).
bool identity_known(uint8_t who) {
  return who == 0x68 || who == 0x70 || who == 0x71 || who == 0x73;
}
}  // namespace

bool Mpu6050Sensor::writeReg(uint8_t reg, uint8_t value) {
  Wire.beginTransmission(MPU6050_I2C_ADDR);
  Wire.write(reg);
  Wire.write(value);
  return Wire.endTransmission() == 0;
}

bool Mpu6050Sensor::readReg(uint8_t reg, uint8_t& value) {
  Wire.beginTransmission(MPU6050_I2C_ADDR);
  Wire.write(reg);
  if (Wire.endTransmission(false) != 0) {
    return false;
  }
  if (Wire.requestFrom((uint8_t)MPU6050_I2C_ADDR, (uint8_t)1) != 1) {
    return false;
  }
  value = Wire.read();
  return true;
}

bool Mpu6050Sensor::readBytes(uint8_t reg, uint8_t* buffer, uint8_t length) {
  Wire.beginTransmission(MPU6050_I2C_ADDR);
  Wire.write(reg);
  if (Wire.endTransmission(false) != 0) {
    return false;
  }
  if (Wire.requestFrom((uint8_t)MPU6050_I2C_ADDR, length) != length) {
    return false;
  }
  for (uint8_t i = 0; i < length; ++i) {
    buffer[i] = Wire.read();
  }
  return true;
}

bool Mpu6050Sensor::begin() {
  uint8_t who = 0;
  if (!readReg(REG_WHO_AM_I, who)) {
    ok_ = false;
    return false;
  }
  who_ = who;

  if (who == 0x00 || who == 0xFF) {
    // Bus returned a stuck value: the sensor is absent or not responding.
    ok_ = false;
    return false;
  }
  if (!identity_known(who)) {
    mm_diag::warn("mpu6050: unrecognised WHO_AM_I, using MPU6050 register map");
  }

  // Wake up (use internal clock), then set filters and full scales.
  writeReg(REG_PWR_MGMT_1, 0x00);
  delay(50);
  writeReg(REG_SMPLRT_DIV, 0x04);   // 1 kHz / (1 + 4) = 200 Hz
  writeReg(REG_CONFIG, 0x03);       // DLPF ~44 Hz
  writeReg(REG_GYRO_CONFIG, 0x00);  // +/-250 deg/s
  writeReg(REG_ACCEL_CONFIG, 0x00); // +/-2 g
  delay(10);

  // Confirm the device still answers after configuration.
  uint8_t check = 0;
  if (!readReg(REG_WHO_AM_I, check)) {
    ok_ = false;
    return false;
  }
  ok_ = true;
  return true;
}

bool Mpu6050Sensor::read(float& ax, float& ay, float& az,
                         float& gx, float& gy, float& gz,
                         float& accel_magnitude) {
  if (!ok_) {
    return false;
  }

  // 14 bytes: accel x/y/z (6), temperature (2), gyro x/y/z (6).
  uint8_t raw[14];
  if (!readBytes(REG_ACCEL_XOUT_H, raw, sizeof(raw))) {
    ok_ = false;  // drop out on bus error; retry logic will re-init
    return false;
  }

  auto s16 = [](const uint8_t* p) -> int16_t {
    return (int16_t)((p[0] << 8) | p[1]);
  };

  const int16_t raw_ax = s16(&raw[0]);
  const int16_t raw_ay = s16(&raw[2]);
  const int16_t raw_az = s16(&raw[4]);
  // raw[6..7] temperature, unused.
  const int16_t raw_gx = s16(&raw[8]);
  const int16_t raw_gy = s16(&raw[10]);
  const int16_t raw_gz = s16(&raw[12]);

  // Provisional scaling (+/-2 g and +/-250 deg/s full scale).
  ax = (raw_ax / MPU6050_ACCEL_LSB_PER_G) * GRAVITY_MS2;
  ay = (raw_ay / MPU6050_ACCEL_LSB_PER_G) * GRAVITY_MS2;
  az = (raw_az / MPU6050_ACCEL_LSB_PER_G) * GRAVITY_MS2;
  gx = (raw_gx / MPU6050_GYRO_LSB_PER_DPS) * MM_DEG_TO_RAD;
  gy = (raw_gy / MPU6050_GYRO_LSB_PER_DPS) * MM_DEG_TO_RAD;
  gz = (raw_gz / MPU6050_GYRO_LSB_PER_DPS) * MM_DEG_TO_RAD;

  accel_magnitude = sqrtf(ax * ax + ay * ay + az * az);
  return true;
}
