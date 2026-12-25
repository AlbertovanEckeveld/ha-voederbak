  
#include <WiFi.h>                                                   // include de WiFi library
#include "secrets.h"

const unsigned long WIFI_CHECK_INTERVAL = 10000;                    // elke 10 seconden wordt de wifi verbinding gecheckt
unsigned long laatsteWifiCheck = 0;

void connectWifi() {                                                // functie die de WiFi verbinding opzet, zonder erop te wachten
  WiFi.mode(WIFI_STA);                                              // WiFi modus WiFi_STA

  WiFi.setHostname("AlbertoVE-voederbak");                          // zet de hostname van de ESP32

  WiFi.begin(WIFI_SSID, WIFI_WACHTWOORD);                           // probeer een verbinding op te zetten met de gegeven SSID en wachtwoord

  laatsteWifiCheck = millis();
  Serial.println("Verbinden met WiFi");
}

void checkWifi() {                                                  // functie die de WiFi verbinding controleert en herstelt als de verbinding verloren is

  if (WiFi.status() == WL_CONNECTED) {                              // de verbinding is nog gewoon actief
    laatsteWifiCheck = millis();
    return;
  }

  if (millis() - laatsteWifiCheck >= WIFI_CHECK_INTERVAL) {         // als de verbinding niet actief is, probeer het elke WIFI_CHECK_INTERVAL opnieuw
    Serial.println("WiFi kwijt, opnieuw verbinden...");
    connectWifi();
  }
}

int wifiSignaal() {                                                 // sterkte van het signaal in dBm
  int rssi = WiFi.RSSI();
  return rssi < 0 ? rssi : 0;
}
