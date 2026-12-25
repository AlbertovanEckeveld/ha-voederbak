/*
 * Kopieer dit bestand naar secrets.h en vul het in.
 * secrets.h staat in .gitignore en mag nooit in git komen.
 */
#pragma once

#define WIFI_SSID ""
#define WIFI_WACHTWOORD ""

#define MQTT_SERVER ""
#define MQTT_POORT 1883                           // 8883 met TLS
#define MQTT_WACHTWOORD ""              // de gebruikersnaam is het id van de voederbak

#define NTP_SERVER ""                 // eigen tijdserver, daarna volgen de publieke

// Met TLS: zet hier de inhoud van ca.crt tussen de haakjes. Leeg = zonder TLS, alleen om te testen.
#define MQTT_CA R"()"
