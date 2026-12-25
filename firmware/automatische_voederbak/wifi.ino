#include <WiFi.h>                                                   // include the WiFi library
#include "secrets.h"

const unsigned long WIFI_CHECK_INTERVAL = 10000;                    // try to reconnect every 10 seconds
unsigned long lastWifiCheck = 0;

void connectWifi() {                                                // set up the WiFi connection, without waiting for it
  WiFi.mode(WIFI_STA);

  WiFi.setHostname("AlbertoVE-voederbak");                          // set the hostname of the ESP32

  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);                             // try to connect with the given SSID and password

  lastWifiCheck = millis();
  Serial.println("Connecting to WiFi");
}

void checkWifi() {                                                  // check the WiFi connection and restore it if it was lost

  if (WiFi.status() == WL_CONNECTED) {                              // the connection is still fine
    lastWifiCheck = millis();
    return;
  }

  if (millis() - lastWifiCheck >= WIFI_CHECK_INTERVAL) {            // no connection: try again every WIFI_CHECK_INTERVAL
    Serial.println("WiFi lost, reconnecting...");
    connectWifi();
  }
}

int wifiSignal() {                                                  // signal strength in dBm
  int rssi = WiFi.RSSI();
  return rssi < 0 ? rssi : 0;
}
