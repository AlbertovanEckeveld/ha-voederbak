/*
 * Shared types and functions of the feeder.
 */
#pragma once

#include <Arduino.h>
#include <ArduinoJson.h>
#include <initializer_list>

enum FlapStatus : uint8_t {                       // all states of a flap, same order as statusText
  FLAP_CLOSED,
  FLAP_OPENING,
  FLAP_OPEN,
  FLAP_CLOSING,
  FLAP_STOPPED,                                   // stopped between open and closed
  FLAP_UNKNOWN                                    // for example after a power cut during a move
};

enum Position : uint8_t {                         // how certain is the position of the flap
  POSITION_NONE,
  POSITION_CONFIRMED,                             // measured with a sensor
  POSITION_ASSUMED                                // based on the running time
};

enum Fault : uint8_t { FAULT_NONE, FAULT_OPEN_TIMEOUT, FAULT_CLOSE_TIMEOUT };

enum Source : uint8_t { FROM_SCHEDULE, FROM_COMMAND, FROM_LOCAL, FROM_SYSTEM };

enum EventType : uint8_t {                        // same order as eventText
  EVENT_OPENING, EVENT_OPEN_CONFIRMED, EVENT_OPEN_FAILED, EVENT_CLOSING, EVENT_CLOSE_ASSUMED, EVENT_CLOSE_FAILED,
  EVENT_STOPPED, EVENT_FEEDING_MISSED, EVENT_EMERGENCY_STOP_PRESSED, EVENT_EMERGENCY_STOP_RELEASED,
  EVENT_FAULT_RESET, EVENT_CONFIG_APPLIED, EVENT_CONFIG_REJECTED, EVENT_BOOT
};

enum Reason : uint8_t {                           // reasons in messages, same order as reasonText
  REASON_NONE, REASON_POWER_ON, REASON_COMMAND, REASON_WATCHDOG, REASON_BROWNOUT, REASON_OTHER, REASON_NO_TIME,
  REASON_EMERGENCY_STOP, REASON_FAULT, REASON_POWER_LOSS, REASON_INVALID, REASON_INVALID_SCHEDULE, REASON_OVERLAP,
  REASON_STALE_REVISION, REASON_EXPIRED, REASON_BUSY, REASON_UNKNOWN_FEEDING
};

enum Result : uint8_t { RESULT_NONE, RESULT_CONFIRMED, RESULT_PARTIAL, RESULT_FAILED, RESULT_MISSED };

const int ID_LENGTH = 37;                         // longest id of a command, plus the closing zero
const int MAX_FEEDINGS = 24;                      // most feedings per day

struct MotorStatus {                              // everything about one motor
  FlapStatus status;
  Position position;
  Fault fault;
  bool active;                                    // a move is in progress
  bool running;                                   // the relay is on
  int attempt;
  unsigned long startTime;                        // start of this attempt
  unsigned long offSince;                         // when the relay was last switched off
  uint32_t openUntil;                             // until when the flap must be open, 0 = closed
  bool openBySchedule;                            // openUntil belongs to a feeding
  Source source;                                  // who started the move
  char command[ID_LENGTH];                        // id of the command that started the move
};

struct Settings {                                 // settings from Home Assistant
  uint32_t revision;
  bool enabled;
  uint8_t feedDuration;                           // minutes
  uint8_t count;
  uint16_t schedule[MAX_FEEDINGS];                // minutes after midnight
};

struct Feeding {                                  // the feeding in progress
  bool active;
  uint32_t start;
  uint32_t end;
  int8_t opened[2];                               // per flap: -1 = still busy, 0 = failed, 1 = open
};

struct LogEvent {                                 // a line in the history (16 bytes, see storage.ino)
  uint32_t seq;
  uint32_t time;                                  // 0 = the clock was not set
  uint32_t revision;
  uint8_t type : 4;
  uint8_t source : 4;
  uint8_t flap;                                   // 0 = the whole feeder
  uint8_t attempt;
  uint8_t reason;
};

struct SavedState {                               // everything that must survive a restart
  uint32_t checkedUntil;                          // feedings up to here have been handled, 0 = unknown
  uint32_t lastStarted;
  uint32_t blockedFeeding;
  uint32_t lastFeeding;
  uint32_t rejectedRevision;
  uint32_t openUntil[2];
  Feeding feeding;
  uint8_t status[2];
  uint8_t position[2];
  uint8_t fault[2];
  bool openBySchedule[2];
  bool latched;                                   // the emergency stop was pressed and has not been reset
  uint8_t blockedReason;
  uint8_t lastResult;
  uint8_t rejectedReason;
};

struct CommandResult {
  char id[ID_LENGTH];
  Reason reason;
};

struct StateContent {                             // when something changes here, a new state is sent
  uint32_t next, last, oldest, seq;
  uint8_t status[2], position[2], fault[2];
  uint8_t emergency, clock, result;
};

struct NetworkMessage {
  char* topic;                                    // empty for connected and disconnected
  char* text;
  size_t length;
  bool retained;
  bool connected;
};

// control_logic.ino
void feederLogic();
void rebaseSchedule();
void applyScheduleToFlaps();
void orderFeeding(uint32_t feeding, const char* id);
uint32_t nextFeeding(uint32_t after);
uint32_t currentFeeding();
Reason checkSchedule(const Settings& candidate);
void setFeedingResult(int i, bool opened);
void runSchedule();
void moveToRightPosition(int i);

// open.ino, close.ino
void startMotorOpen(int i);
void startMotorClose(int i);
void startOpening(int i, Source source, const char* command);
void processOpening(int i);
void startClosing(int i, Source source, const char* command);
void processClosing(int i);

// motors.ino
void allRelaysOff();
void setupMotors();
void switchOffMotor1Closing();
void switchOffMotor1Opening();
void switchOffMotor2Closing();
void switchOffMotor2Opening();
void switchOnMotor1Closing();
void switchOnMotor1Opening();
void switchOnMotor2Closing();
void switchOnMotor2Opening();

// movement.ino
bool startMove(int i, FlapStatus moving, FlapStatus target, Source source, const char* command);
void beginAttempt(int i, int attempt);
bool runMotor(int i);
bool stopMotor(int i);
void failMotor(int i, Fault fault, EventType event);
void checkEmergencyStop();
bool emergencyStopActive();
void readFlapAtBoot(int i);

// sensor.ino
void setupSensors();
bool motorIsOpen(int i);
bool emergencyStopPressed();

// time.ino
void setupTimeZone();
void setupTime();
void printCurrentTime();
uint32_t currentTime();
uint32_t uptimeSeconds();
uint32_t makeTime(long day, int minutes);
long dayOf(uint32_t timestamp);

// wifi.ino, mqtt.ino
void connectWifi();
void checkWifi();
int wifiSignal();
const char* feederId();
void startNetwork();
void processNetwork();
void publish(const char* topic, const char* text, bool retain);

// messages.ino
void brokerConnected();
void brokerDisconnected();
void handleMessage(const char* topic, const char* text, size_t length, bool retained);
void sendState();
void sendStateIfNeeded();
void sendEvent(const LogEvent& event);

// events.ino
void logEvent(EventType type, Source source, int flap, const char* command, int attempt, Reason reason, uint32_t revision);
void acknowledge(const char* log, uint32_t seq);
void resendEvents();
void resendIfNeeded();
uint32_t oldestSeq();

// storage.ino
void loadStorage();
void saveState();
void saveSettings();
void saveEvent(const LogEvent& event);
void saveAcked();
void saveRestart(const char* id);
Reason readRestart(char* id);
