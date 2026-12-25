/*
 * Kopieer dit bestand naar secrets.h en vul het in.
 * secrets.h staat in .gitignore en mag nooit in git komen.
 */
#pragma once

#define WIFI_SSID "naam-van-je-wifi"
#define WIFI_WACHTWOORD "wachtwoord"

#define MQTT_SERVER "192.168.1.10"
#define MQTT_POORT 1883                           // 8883 met TLS
#define MQTT_WACHTWOORD "wachtwoord"              // de gebruikersnaam is het id van de voederbak

#define NTP_SERVER "192.168.1.10"                 // eigen tijdserver, daarna volgen de publieke

// Met TLS: zet hier de inhoud van ca.crt tussen de haakjes. Leeg = zonder TLS, alleen om te testen.
#define MQTT_CA R"()"
