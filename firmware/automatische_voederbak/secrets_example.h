/*
 * Copy this file to secrets.h and fill it in.
 * secrets.h is listed in .gitignore and must never end up in git.
 */
#pragma once

#define WIFI_SSID ""
#define WIFI_PASSWORD ""

#define MQTT_SERVER ""
#define MQTT_PORT 1883                            // 8883 with TLS
#define MQTT_PASSWORD ""                  // the username is the id of the feeder

#define NTP_SERVER ""                 // your own time server, the public ones come after it

// With TLS: put the contents of ca.crt between the parentheses. Empty = without TLS, only for testing.
#define MQTT_CA R"()"
