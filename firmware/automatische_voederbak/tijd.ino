
#include <esp_timer.h>
#include <time.h>                                               // include de time library
#include "secrets.h"

const uint32_t EERSTE_GELDIGE_TIJD = 1700000000;                // daarvoor is de klok nog niet gelijkgezet

void setupTime() {                                              // zet de klok gelijk, op de achtergrond en daarna elk uur opnieuw
  // Nederlandse tijd
  configTzTime(
    "CET-1CEST,M3.5.0/02,M10.5.0/03",
    NTP_SERVER,
    "pool.ntp.org",
    "time.nist.gov"
  );
}

uint32_t secondenAan() {                                        // millis() begint na 49 dagen opnieuw, deze teller niet
  return esp_timer_get_time() / 1000000;
}

uint32_t nuTijd() {                                             // seconden sinds 1970, of 0 als de klok niet gelijk staat
  time_t nu = time(nullptr);
  return nu > (time_t)EERSTE_GELDIGE_TIJD ? (uint32_t)nu : 0;
}

long dagNummer(int jaar, int maand, int dag) {                  // dagen sinds 1-1-1970
  jaar -= maand <= 2;
  long era = jaar / 400;
  long jaarInEra = jaar - era * 400;
  long dagInJaar = (153 * (maand + (maand > 2 ? -3 : 9)) + 2) / 5 + dag - 1;
  return era * 146097 + jaarInEra * 365 + jaarInEra / 4 - jaarInEra / 100 + dagInJaar - 719468;
}

long dagVan(uint32_t tijd) {                                    // dagnummer in Nederlandse tijd
  time_t t = tijd;
  struct tm lokaal;
  localtime_r(&t, &lokaal);
  return dagNummer(lokaal.tm_year + 1900, lokaal.tm_mon + 1, lokaal.tm_mday);
}

uint32_t maakTijd(long dag, int minuten) {                      // Nederlandse tijd op een dag, omgerekend naar seconden sinds 1970
  for (int verschil = 2; verschil >= 1; verschil--) {           // eerst als zomertijd, dan als wintertijd
    time_t t = (time_t)dag * 86400 + minuten * 60 - verschil * 3600;
    struct tm lokaal;
    localtime_r(&t, &lokaal);
    if (lokaal.tm_hour * 60 + lokaal.tm_min == minuten) {
      return t;
    }
  }
  return (time_t)dag * 86400 + 3600;                            // tijd bestaat niet door de overgang naar zomertijd: neem 03:00
}

void printCurrentTime() {
  char buffer[32];
  time_t nu = nuTijd();

  if (nu) {
    struct tm timeinfo;
    localtime_r(&nu, &timeinfo);

    strftime(buffer, sizeof(buffer),
             "%d-%m-%Y %H:%M:%S",
             &timeinfo);

    Serial.println(buffer);

  } else {
    Serial.println("Geen tijd beschikbaar");
  }
}
