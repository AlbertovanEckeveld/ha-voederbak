// Runs the feeder firmware on a computer, driven by commands on stdin.
//
// Usage: host <flash file> <reset reason> <unix time> <pins>
//   T <unix time> <synced> <pins>   let the loop run once
//   C | D                           broker connected | disconnected
//   M <retained> <topic> <size>     message, followed by its bytes
// <pins> holds the levels of GPIO 0 to 10, such as 11111111111.
// Each command prints the published messages, the relays and a dot.
#include "Arduino.h"
#include "Preferences.h"
#include "esp_system.h"
#include <random>
#include <string>

std::string flash_path;
SerialShim Serial;
EspShim ESP;
static double now, booted;
static bool synced = false, restarted = false;
static int levels[22];
static int outputs[22];
static int reset_reason;

unsigned long millis() { return (uint32_t)((now - booted) * 1000); }
int64_t esp_timer_get_time() { return (now - booted) * 1000000; }
void delay(unsigned long) {}
int digitalRead(int pin) { return levels[pin]; }
void digitalWrite(int pin, int value) { outputs[pin] = value; }
void pinMode(int, int) {}
void enableLoopWDT() {}
time_t fake_time(time_t*) { return synced ? (time_t)now : 0; }
void EspShim::restart() { restarted = true; }
esp_reset_reason_t esp_reset_reason() { return (esp_reset_reason_t)reset_reason; }
uint32_t esp_random() { return (uint32_t)std::random_device()(); }
void configTzTime(const char* zone, const char*, const char*, const char*) { setenv("TZ", zone, 1); tzset(); }

#include "voederbak.h"
#include "automatische_voederbak.ino"
#include "aansturing_logica.ino"
#include "berichten.ino"
#include "beweging.ino"
#include "dicht.ino"
#include "gebeurtenissen.ino"
#include "motors.ino"
#include "openen.ino"
#include "opslag.ino"
#include "sensor.ino"
#include "tijd.ino"

const char* voederbakId() { return "0251a0000001"; }
int wifiSignaal() { return -60; }
void startNetwerk() { setupTime(); }
void verwerkNetwerk() {}
void publiceer(const char* topic, const char* text, bool retain) {
  if (verbonden) printf("P %d %s %s\n", retain, topic, text);
}

static void read_pins(const char* text) {
  for (int pin = 0; text[pin]; pin++) levels[pin] = text[pin] == '1' ? HIGH : LOW;
}

static void done() {
  printf("R %d%d%d%d %d %u\n.\n", outputs[MOTOR1_2], outputs[MOTOR1_1], outputs[MOTOR2_2], outputs[MOTOR2_1],
         herstartOp != 0, laatsteSeq);
  fflush(stdout);
}

int main(int, char** arguments) {
  flash_path = arguments[1];
  reset_reason = atoi(arguments[2]);
  now = booted = atof(arguments[3]);
  read_pins(arguments[4]);
  setup();
  done();
  char command;
  while (scanf(" %c", &command) == 1) {
    char text[64];
    if (command == 'T') {
      int is_synced;
      if (scanf("%lf %d %63s", &now, &is_synced, text) != 3) return 1;
      synced = is_synced;
      read_pins(text);
      loop();
    } else if (command == 'C') {
      brokerVerbonden();
    } else if (command == 'D') {
      brokerVerbroken();
    } else if (command == 'M') {
      int retained;
      size_t size;
      if (scanf("%d %63s %zu", &retained, text, &size) != 3) return 1;
      getchar();
      std::string payload(size, 0);
      if (fread(payload.data(), 1, size, stdin) != size) return 1;
      verwerkBericht(text, payload.c_str(), size, retained);
    }
    done();
  }
}
