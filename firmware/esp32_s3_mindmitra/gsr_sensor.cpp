/*
 * MindMitra ESP32-S3 firmware - GSR / EDA analog input implementation.
 */

#include "gsr_sensor.h"

#include "config.h"

void GsrSensor::begin() {
  analogReadResolution(ADC_RESOLUTION_BITS);
  // Widest input attenuation so the module's output range is usable.
  // The exact input voltage range depends on the board; see firmware/README.md.
  analogSetPinAttenuation(GSR_ADC_PIN, GSR_ADC_ATTENUATION);
}

int GsrSensor::read() {
  return analogRead(GSR_ADC_PIN);
}
