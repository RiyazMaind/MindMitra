#include "link.h"

#include "sdkconfig.h"
#include <BLE2902.h>
#include <BLEDevice.h>
#include <BLEServer.h>
#include <BLEUtils.h>
#include <string.h>

#include "config.h"

namespace {

BLEServer* g_server = nullptr;
BLECharacteristic* g_tx = nullptr;
volatile bool g_connected = false;
volatile uint16_t g_mtu = 23;
uint32_t g_next_adv_ms = 0;

class ServerCallbacks : public BLEServerCallbacks {
  void onConnect(BLEServer* server) override {
    g_connected = true;
    (void)server;
  }

  void onDisconnect(BLEServer* server) override {
    g_connected = false;
    g_mtu = 23;
    server->startAdvertising();
  }

#if defined(CONFIG_BLUEDROID_ENABLED)
  void onMtuChanged(BLEServer* server, esp_ble_gatts_cb_param_t* param) override {
    (void)server;
    if (param != nullptr && param->mtu.mtu > 23) {
      g_mtu = param->mtu.mtu;
    }
  }
#endif

#if defined(CONFIG_NIMBLE_ENABLED)
  void onMtuChanged(BLEServer* server, ble_gap_conn_desc* desc, uint16_t mtu) override {
    (void)server;
    (void)desc;
    if (mtu > 23) {
      g_mtu = mtu;
    }
  }
#endif
};

void ble_notify(const uint8_t* data, size_t len) {
  if (!g_connected || g_tx == nullptr || data == nullptr || len == 0) {
    return;
  }
  uint16_t mtu = g_mtu;
  size_t payload = (mtu > 3) ? (size_t)(mtu - 3) : 20;
  if (payload < 20) {
    payload = 20;
  }
  while (len > 0) {
    const size_t n = (len < payload) ? len : payload;
    g_tx->setValue(data, n);
    g_tx->notify();
    data += n;
    len -= n;
  }
}

}  // namespace

void mm_link_begin() {
  BLEDevice::init(MINDMITRA_BLE_NAME);
  BLEDevice::setMTU(185);

  g_server = BLEDevice::createServer();
  g_server->setCallbacks(new ServerCallbacks());

  BLEService* service = g_server->createService(MINDMITRA_BLE_SERVICE_UUID);
  g_tx = service->createCharacteristic(
      MINDMITRA_BLE_TX_UUID, BLECharacteristic::PROPERTY_NOTIFY);
  g_tx->addDescriptor(new BLE2902());

  BLECharacteristic* rx = service->createCharacteristic(
      MINDMITRA_BLE_RX_UUID,
      BLECharacteristic::PROPERTY_WRITE | BLECharacteristic::PROPERTY_WRITE_NR);
  (void)rx;

  service->start();

  BLEAdvertising* advertising = BLEDevice::getAdvertising();
  advertising->addServiceUUID(MINDMITRA_BLE_SERVICE_UUID);
  advertising->setScanResponse(true);
  advertising->start();
  g_next_adv_ms = millis() + 1000;
}

void mm_link_poll() {
  if (g_server == nullptr || g_connected) {
    return;
  }
  const uint32_t now = millis();
  if ((int32_t)(now - g_next_adv_ms) < 0) {
    return;
  }
  g_next_adv_ms = now + 1000;
  if (g_server->getConnectedCount() == 0) {
    g_server->startAdvertising();
  }
}

void mm_link_write(const uint8_t* data, size_t len) {
  if (data == nullptr || len == 0) {
    return;
  }
  Serial.write(data, len);
  ble_notify(data, len);
}

void mm_link_print(const char* text) {
  if (text == nullptr) {
    return;
  }
  mm_link_write(reinterpret_cast<const uint8_t*>(text), strlen(text));
}

void mm_link_println(const char* text) {
  mm_link_print(text);
  mm_link_print("\n");
}

void mm_link_printf(const char* fmt, ...) {
  char buf[256];
  va_list args;
  va_start(args, fmt);
  const int n = vsnprintf(buf, sizeof(buf), fmt, args);
  va_end(args);
  if (n <= 0) {
    return;
  }
  const size_t len = (n < (int)sizeof(buf)) ? (size_t)n : sizeof(buf) - 1;
  mm_link_write(reinterpret_cast<const uint8_t*>(buf), len);
}
