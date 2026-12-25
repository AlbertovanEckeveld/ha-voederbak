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
static int modes[22];
static double off_since[22];
static int reset_reason;

unsigned long millis() { return (uint32_t)((now - booted) * 1000); }
int64_t esp_timer_get_time() { return (now - booted) * 1000000; }
void delay(unsigned long) {}
void pinMode(int pin, int mode) { modes[pin] = mode; }
int digitalRead(int pin) {
  if (modes[pin] == OUTPUT) abort();
  return levels[pin];
}
void digitalWrite(int pin, int value);
void enableLoopWDT() {}
time_t fake_time(time_t*) { return synced ? (time_t)now : 0; }
void EspShim::restart() { restarted = true; }
esp_reset_reason_t esp_reset_reason() { return (esp_reset_reason_t)reset_reason; }
uint32_t esp_random() { return (uint32_t)std::random_device()(); }
void configTzTime(const char* zone, const char*, const char*, const char*) { setenv("TZ", zone, 1); tzset(); }


#include "feeder.h"
#include "automatische_voederbak.ino"
#include "close.ino"
#include "control_logic.ino"
#include "events.ino"
#include "messages.ino"
#include "motors.ino"
#include "movement.ino"
#include "open.ino"
#include "sensor.ino"
#include "storage.ino"
#include "time.ino"

static void fail(const char* text) {
  printf("%s\n", text);
  fflush(stdout);
  exit(1);
}

// Guards what must never happen to the motors, at every single write.
void digitalWrite(int pin, int value) {
  if (modes[pin] != OUTPUT) fail("relay pin is not an output");
  if (outputs[pin] && !value) off_since[pin] = now;
  if (!outputs[pin] && value) {
    int opposite = pin == MOTOR1_1 ? MOTOR1_2 : pin == MOTOR1_2 ? MOTOR1_1 : pin == MOTOR2_1 ? MOTOR2_2 : MOTOR2_1;
    if (outputs[opposite]) fail("both directions at the same time");
    if (now - off_since[opposite] < 0.5) fail("reversed without a pause");
    if (levels[EMERGENCY_STOP] == EMERGENCY_STOP_ACTIVE) fail("started during the emergency stop");
  }
  outputs[pin] = value;
}

const char* feederId() { return "0251a0000001"; }
int wifiSignal() { return -60; }
void startNetwork() {}  // the real one sets the clock later, in the background
void processNetwork() {}
void publish(const char* topic, const char* text, bool retain) {
  if (connected) printf("P %d %s %s\n", retain, topic, text);
}

static void read_pins(const char* text) {
  for (int pin = 0; text[pin]; pin++) levels[pin] = text[pin] == '1' ? HIGH : LOW;
}

static void done() {
  for (int pin : relays) if (modes[pin] != OUTPUT) fail("relay pin is not an output");
  printf("R %d%d%d%d %d %u\n.\n", outputs[MOTOR1_2], outputs[MOTOR1_1], outputs[MOTOR2_2], outputs[MOTOR2_1],
         restartAt != 0, lastSeq);
  fflush(stdout);
}

int main(int, char** arguments) {
  flash_path = arguments[1];
  reset_reason = atoi(arguments[2]);
  now = booted = atof(arguments[3]);
  for (double& moment : off_since) moment = booted;
  setenv("TZ", "UTC", 1);  // like the ESP32 after a restart
  tzset();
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
      brokerConnected();
    } else if (command == 'D') {
      brokerDisconnected();
    } else if (command == 'M') {
      int retained;
      size_t size;
      if (scanf("%d %63s %zu", &retained, text, &size) != 3) return 1;
      getchar();
      std::string payload(size, 0);
      if (fread(payload.data(), 1, size, stdin) != size) return 1;
      handleMessage(text, payload.c_str(), size, retained);
    }
    done();
  }
}
