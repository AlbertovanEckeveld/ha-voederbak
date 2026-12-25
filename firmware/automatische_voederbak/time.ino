#include <esp_timer.h>
#include <time.h>                                               // include the time library
#include "secrets.h"

const char* const TIME_ZONE = "CET-1CEST,M3.5.0/02,M10.5.0/03"; // Dutch time
const uint32_t FIRST_VALID_TIME = 1700000000;                   // before this the clock has not been set yet

void setupTimeZone() {
  setenv("TZ", TIME_ZONE, 1);
  tzset();
}

void setupTime() {                                              // set the clock, in the background and again every hour
  configTzTime(
    TIME_ZONE,
    NTP_SERVER,
    "pool.ntp.org",
    "time.nist.gov"
  );
}

uint32_t uptimeSeconds() {                                      // millis() starts again after 49 days, this counter does not
  return esp_timer_get_time() / 1000000;
}

uint32_t currentTime() {                                        // seconds since 1970, or 0 if the clock has not been set
  time_t t = time(nullptr);
  return t > (time_t)FIRST_VALID_TIME ? (uint32_t)t : 0;
}

long dayNumber(int year, int month, int day) {                  // days since 1-1-1970
  year -= month <= 2;
  long era = year / 400;
  long yearOfEra = year - era * 400;
  long dayOfYear = (153 * (month + (month > 2 ? -3 : 9)) + 2) / 5 + day - 1;
  return era * 146097 + yearOfEra * 365 + yearOfEra / 4 - yearOfEra / 100 + dayOfYear - 719468;
}

long dayOf(uint32_t timestamp) {                                // day number in Dutch time
  time_t t = timestamp;
  struct tm local;
  localtime_r(&t, &local);
  return dayNumber(local.tm_year + 1900, local.tm_mon + 1, local.tm_mday);
}

uint32_t makeTime(long day, int minutes) {                      // Dutch time on a day, converted to seconds since 1970
  for (int offset = 2; offset >= 1; offset--) {                 // first as summer time, then as winter time
    time_t t = (time_t)day * 86400 + minutes * 60 - offset * 3600;
    struct tm local;
    localtime_r(&t, &local);
    if (local.tm_hour * 60 + local.tm_min == minutes) {
      return t;
    }
  }
  return (time_t)day * 86400 + 3600;                            // skipped by the change to summer time: use 03:00
}

void printCurrentTime() {
  char buffer[32];
  time_t t = currentTime();

  if (t) {
    struct tm timeinfo;
    localtime_r(&t, &timeinfo);

    strftime(buffer, sizeof(buffer),
             "%d-%m-%Y %H:%M:%S",
             &timeinfo);

    Serial.println(buffer);

  } else {
    Serial.println("No time available");
  }
}
