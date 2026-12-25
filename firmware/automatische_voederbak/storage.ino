// Flash storage. It is only written when something has changed.

#include <Preferences.h>
#include <esp_system.h>

Preferences storage;
SavedState stateInFlash;

void loadStorage() {
  storage.begin("feeder", false);

  storage.getBytes("settings", &settings, sizeof(settings));
  bool known = storage.getBytes("state", &saved, sizeof(saved)) == sizeof(saved);

  if (storage.getString("log", logId, sizeof(logId)) == 0) {              // first start, or the flash was erased
    snprintf(logId, sizeof(logId), "%08lx", (unsigned long)esp_random());
    storage.putString("log", logId);
  }

  ackedSeq = storage.getUInt("acked", 0);
  lastSeq = ackedSeq;
  for (int i = 0; i < MAX_EVENTS; i++) {
    char key[16];
    snprintf(key, sizeof(key), "e%d", i);
    if (storage.isKey(key) && storage.getBytes(key, &eventLog[i], sizeof(LogEvent)) == sizeof(LogEvent)) {
      lastSeq = max(lastSeq, eventLog[i].seq);
    }
  }

  char command[ID_LENGTH];
  Reason reason = readRestart(command);

  if (reason == REASON_POWER_ON) {                                        // only a power cut clears faults
    saved.latched = false;
  }

  for (int i = 0; i < 2; i++) {
    MotorStatus& motor = motors[i];
    motor.status = known ? (FlapStatus)saved.status[i] : FLAP_UNKNOWN;
    motor.position = known ? (Position)saved.position[i] : POSITION_NONE;
    motor.fault = reason == REASON_POWER_ON ? FAULT_NONE : (Fault)saved.fault[i];
    motor.openUntil = saved.openUntil[i];
    motor.openBySchedule = saved.openBySchedule[i];
    readFlapAtBoot(i);
  }

  logEvent(EVENT_BOOT, reason == REASON_COMMAND ? FROM_COMMAND : FROM_SYSTEM, 0, command, 0, reason, 0);
}

void saveState() {
  for (int i = 0; i < 2; i++) {
    MotorStatus& motor = motors[i];                                       // after a power cut during a move the position is unknown
    saved.status[i] = motor.active ? FLAP_UNKNOWN : motor.status;
    saved.position[i] = motor.active ? POSITION_NONE : motor.position;
    saved.fault[i] = motor.fault;
    saved.openUntil[i] = motor.openUntil;
    saved.openBySchedule[i] = motor.openBySchedule;
  }
  if (memcmp(&saved, &stateInFlash, sizeof(saved)) != 0) {
    storage.putBytes("state", &saved, sizeof(saved));
    memcpy(&stateInFlash, &saved, sizeof(saved));
  }
}

void saveSettings() {
  storage.putBytes("settings", &settings, sizeof(settings));
}

void saveEvent(const LogEvent& event) {
  char key[16];
  snprintf(key, sizeof(key), "e%d", (int)(event.seq % MAX_EVENTS));
  storage.putBytes(key, &event, sizeof(event));
}

void saveAcked() {
  storage.putUInt("acked", ackedSeq);
}

void saveRestart(const char* id) {                                        // remember which command asked for the restart
  storage.putString("restart", id);
}

Reason readRestart(char* id) {                                            // why did the feeder start
  id[0] = 0;
  if (storage.isKey("restart")) {
    storage.getString("restart", id, ID_LENGTH);
    storage.remove("restart");
  }

  esp_reset_reason_t reset = esp_reset_reason();
  if (reset == ESP_RST_SW && id[0]) {
    return REASON_COMMAND;
  }
  id[0] = 0;

  switch (reset) {
    case ESP_RST_POWERON:
      return REASON_POWER_ON;
    case ESP_RST_PANIC:
    case ESP_RST_INT_WDT:
    case ESP_RST_TASK_WDT:
    case ESP_RST_WDT:
      return REASON_WATCHDOG;
    case ESP_RST_BROWNOUT:
      return REASON_BROWNOUT;
    default:
      return REASON_OTHER;
  }
}
