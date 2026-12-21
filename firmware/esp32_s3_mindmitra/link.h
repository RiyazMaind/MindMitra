#pragma once
/*
 * USB serial + BLE notify for the MindMitra CSV stream.
 *
 * Every protocol line is written to USB Serial and, when a laptop is
 * connected over Bluetooth, notified on the Nordic UART TX characteristic.
 * USB remains available for flashing and bench capture.
 */

#include <Arduino.h>
#include <stdarg.h>

void mm_link_begin();
void mm_link_poll();
void mm_link_write(const uint8_t* data, size_t len);
void mm_link_print(const char* text);
void mm_link_println(const char* text);
void mm_link_printf(const char* fmt, ...);
void mm_vibrate_begin();
