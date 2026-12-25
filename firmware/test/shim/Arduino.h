// Just enough of Arduino to run the feeder logic on a computer.
#pragma once
#include <algorithm>
#include <cctype>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>

using std::max;
using std::min;

#define ARDUINO_USB_CDC_ON_BOOT 0
enum { LOW, HIGH, INPUT, OUTPUT, INPUT_PULLUP };

unsigned long millis();
void delay(unsigned long);
int digitalRead(int pin);
void digitalWrite(int pin, int value);
void pinMode(int pin, int mode);
void enableLoopWDT();
time_t fake_time(time_t*);
#define time(x) fake_time(x)

struct SerialShim {
  void begin(int) {}
  void println(const char* = "") {}
  void print(const char*) {}
  void printf(const char*, ...) {}
};
extern SerialShim Serial;

struct EspShim {
  void restart();
};
extern EspShim ESP;
