/*
 * AlbertoVE Automatic Feeder V2.0
 * Date: 20-07-2026
 *
 * PCB developed by Chris Jansen
 * Programmed by Alberto van Eckeveld
 *
 * Note:
 *
 * This is an automatic hay feeder for horses,
 * with 2 hay racks in total, each with a flap and a motor
 * that moves the flap up and down.
 *
 * The motors come from an automatic roller blind, with a rope attached to the flap through a pulley.
 *
 * Each flap has an open sensor, which detects that the flap has reached its highest point.
 * The closed sensors from the PCB design were never fitted. GPIO 6, meant for one of them, now drives a relay.
 *
 * Since V2.0 the feeder works with Home Assistant, following protocol/v1 in this repository.
 * The schedule and feed duration come from Home Assistant. Without a connection the feeder keeps feeding by itself.
 */

#include "feeder.h"

const bool DEBUG = false;

const int MOTOR1_1 = 3;                                       // GPIO 3 = MOTOR 1 = relay 1 | turns closed
const int MOTOR1_2 = 2;                                       // GPIO 2 = MOTOR 1 = relay 2 | turns open
const int MOTOR2_1 = 1;                                       // GPIO 1 = MOTOR 2 = relay 1 | turns closed
const int MOTOR2_2 = 6;                                       // GPIO 6 = MOTOR 2 = relay 2 | turns open. Remove pull-up R3 from the PCB, see README.md

const int relays[] = {
  MOTOR2_2,
  MOTOR2_1,
  MOTOR1_2,
  MOTOR1_1
};

const int SENSOR_MOTOR1_OPEN = 5;                             // GPIO 5 = SENSOR that tells if the flap of motor 1 is open
const int SENSOR_MOTOR2_OPEN = 7;                             // GPIO 7 = SENSOR that tells if the flap of motor 2 is open

const int EMERGENCY_STOP = 10;                                // GPIO 10 = emergency stop
const int EMERGENCY_STOP_ACTIVE = LOW;                        // LOW = contact to GND closes when pressed. For a contact that opens (safer with a broken wire): HIGH

constexpr bool allDifferent(std::initializer_list<int> pins) {
  for (const int* a = pins.begin(); a != pins.end(); a++) {
    for (const int* b = pins.begin(); b != a; b++) {
      if (*a == *b) {
        return false;
      }
    }
  }
  return true;
}
static_assert(
  allDifferent({MOTOR1_1, MOTOR1_2, MOTOR2_1, MOTOR2_2, SENSOR_MOTOR1_OPEN, SENSOR_MOTOR2_OPEN, EMERGENCY_STOP}),
  "A GPIO is used twice"
);

const int MAX_OPEN_ATTEMPTS = 3;                              // attempts per motor before it counts as faulty

const unsigned long MOTOR1_CLOSE_TIME = 19000;                // 19 seconds | motor 1 takes 19 seconds to close its flap
const unsigned long MOTOR2_CLOSE_TIME = 27000;                // 27 seconds | motor 2 takes 27 seconds to close its flap
const unsigned long MOTOR1_OPEN_TIMEOUT = 20000;              // 20 seconds | longest run of one attempt
const unsigned long MOTOR2_OPEN_TIMEOUT = 30000;              // 30 seconds | longest run of one attempt

const unsigned long MOTOR_PAUSE = 500;                        // a motor stands still this long before it starts again, in any direction

const unsigned long CLOSE_TIME[] = {MOTOR1_CLOSE_TIME, MOTOR2_CLOSE_TIME};
const unsigned long OPEN_TIMEOUT[] = {MOTOR1_OPEN_TIMEOUT, MOTOR2_OPEN_TIMEOUT};

MotorStatus motors[2];                                        // motor 1 and motor 2

Settings settings = {                                         // schedule until Home Assistant sends another one
  0, true, 15, 8,
  {1 * 60, 4 * 60, 7 * 60, 10 * 60, 13 * 60, 16 * 60, 19 * 60, 22 * 60}
};

SavedState saved;                                             // what must survive a restart
bool emergencyPressed = false;                                // is the emergency stop pressed now
bool connected = false;                                       // is there a connection with the MQTT broker
unsigned long restartAt = 0;                                  // when to restart after a command, 0 = not

// History, see events.ino
const int MAX_EVENTS = 64;                                    // number of unacknowledged events that are kept
LogEvent eventLog[MAX_EVENTS];
char eventCommand[MAX_EVENTS][ID_LENGTH];                     // only in memory, lost when the feeder restarts
uint32_t lastSeq = 0;
uint32_t ackedSeq = 0;                                        // Home Assistant has processed everything up to here
char logId[9] = "";
bool resendOnAck = false;                                     // waiting for the first acknowledgement after connecting
unsigned long lastResend = 0;

void setup() {                                                // start-up code
  setupMotors();                                              // first switch all relays off, before anything else

  Serial.begin(115200);
  delay(200);
  Serial.println("AlbertoVE automatic feeder started");

  setupSensors();                                             // set all sensor GPIOs to input
  setupTimeZone();                                            // before the schedule is used: the clock may still be right after a restart
  loadStorage();                                              // load settings, positions and history
  checkEmergencyStop();
  startNetwork();                                             // WiFi, time and MQTT, in the background
  enableLoopWDT();                                            // restart the feeder if the loop hangs

  Serial.println("Start-up complete.");
}

void loop() {                                                 // main loop

  checkEmergencyStop();                                       // before any command is carried out

  if (restartAt) {                                            // a restart was requested, the motors stand still
    if ((int32_t)(millis() - restartAt) >= 0) {
      ESP.restart();
    }
    delay(100);
    return;
  }

  processNetwork();                                           // messages from Home Assistant

  feederLogic();

  saveState();
  sendStateIfNeeded();
  resendIfNeeded();

  if (DEBUG) {
    printCurrentTime();
    Serial.printf("open sensors: %d %d\n", motorIsOpen(0), motorIsOpen(1));
  }

  delay(100);                                                 // pause the CPU for 100 milliseconds
}
