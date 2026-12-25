
// Messages from and to Home Assistant, see protocol/v1/README.md.

const char* const FIRMWARE_VERSION = "2.0.0";
const size_t MAX_MESSAGE = 2048;
const unsigned long STATE_INTERVAL = 60000;
const uint32_t MAX_COMMAND_AGE = 30;                                      // seconds that a command may be valid
const int MAX_RESULTS = 16;

const char* const statusText[] = {"closed", "opening", "open", "closing", "stopped", "unknown"};
const char* const positionText[] = {"none", "confirmed", "assumed"};
const char* const sourceText[] = {"schedule", "command", "local", "system"};
const char* const eventText[] = {
  "opening", "open_confirmed", "open_failed", "closing", "close_assumed", "close_failed",
  "stopped", "feeding_missed", "emergency_stop_pressed", "emergency_stop_released", "fault_reset", "config_applied", "config_rejected", "boot"
};
const char* const reasonText[] = {
  "", "power_on", "command", "watchdog", "brownout", "other", "no_time", "emergency_stop", "fault", "power_loss",
  "invalid", "invalid_schedule", "overlap", "stale_revision", "expired", "busy", "unknown_feeding"
};
const char* const faultText[] = {"", "open_timeout", "close_timeout"};
const char* const resultText[] = {"", "confirmed", "partial", "failed", "missed"};

CommandResult recentResults[MAX_RESULTS];                                 // last results, so a command never runs twice
int nextResult = 0;

StateContent sentState;
unsigned long lastStateSent = 0;

void sendJson(const char* topic, JsonDocument& doc, bool retain) {
  char text[MAX_MESSAGE];
  size_t length = serializeJson(doc, text, sizeof(text));
  if (length > 0 && length < sizeof(text) - 1) {
    publish(topic, text, retain);
  }
}

void sendInfo() {
  JsonDocument doc;
  doc["protocol"] = 1;
  doc["id"] = feederId();
  doc["model"] = "Voederbak ESP32-C3";
  doc["hw_version"] = "1.0";
  doc["fw_version"] = FIRMWARE_VERSION;
  doc["timezone"] = "Europe/Amsterdam";
  for (int i = 0; i < 2; i++) {
    JsonObject flap = doc["flaps"].add<JsonObject>();
    flap["id"] = i + 1;
    flap["closed_sensor"] = false;                                        // never fitted
  }
  sendJson("info", doc, true);
}

void sendSettings() {
  JsonDocument doc;
  doc["revision"] = settings.revision;
  doc["enabled"] = settings.enabled;
  doc["feed_duration_min"] = settings.feedDuration;
  JsonArray times = doc["schedule"].to<JsonArray>();
  for (int i = 0; i < settings.count; i++) {
    char text[8];
    snprintf(text, sizeof(text), "%02d:%02d", settings.schedule[i] / 60, settings.schedule[i] % 60);
    times.add(text);
  }
  doc["last_rejected"] = nullptr;
  if (saved.rejectedReason) {
    JsonObject rejected = doc["last_rejected"].to<JsonObject>();
    rejected["revision"] = saved.rejectedRevision;
    rejected["reason"] = reasonText[saved.rejectedReason];
  }
  sendJson("config/state", doc, true);
}

StateContent stateContent() {
  StateContent s;
  memset(&s, 0, sizeof(s));                                               // also the padding bytes, for memcmp
  s.clock = currentTime() != 0;
  s.next = s.clock ? nextFeeding(currentTime()) : 0;
  s.last = saved.lastFeeding;
  s.result = saved.lastResult;
  s.oldest = oldestSeq();
  s.seq = lastSeq;
  s.emergency = emergencyPressed ? 2 : saved.latched ? 1 : 0;
  for (int i = 0; i < 2; i++) {
    s.status[i] = motors[i].status;
    s.position[i] = motors[i].position;
    s.fault[i] = motors[i].fault;
  }
  return s;
}

void sendState() {
  StateContent s = stateContent();
  sentState = s;
  lastStateSent = millis();

  JsonDocument doc;
  if (s.clock) {
    doc["ts"] = currentTime();
  } else {
    doc["ts"] = nullptr;
  }
  doc["time_synced"] = (bool)s.clock;
  doc["emergency_stop"] = s.emergency == 2 ? "pressed" : s.emergency == 1 ? "latched" : "released";
  for (int i = 0; i < 2; i++) {
    JsonObject flap = doc["flaps"].add<JsonObject>();
    flap["id"] = i + 1;
    flap["state"] = statusText[s.status[i]];
    flap["position_source"] = positionText[s.position[i]];
    flap["fault"] = nullptr;
    if (s.fault[i]) {
      flap["fault"] = faultText[s.fault[i]];
    }
  }
  doc["next_feeding"] = nullptr;
  if (s.next) {
    doc["next_feeding"] = s.next;
  }
  doc["last_feeding"] = nullptr;
  if (s.result) {
    JsonObject last = doc["last_feeding"].to<JsonObject>();
    last["ts"] = s.last;
    last["result"] = resultText[s.result];
  }
  doc["log_id"] = logId;
  doc["oldest_seq"] = s.oldest;
  doc["last_seq"] = s.seq;
  doc["uptime_s"] = uptimeSeconds();
  doc["rssi"] = wifiSignal();
  sendJson("state", doc, true);
}

void sendStateIfNeeded() {
  StateContent s = stateContent();
  if (memcmp(&s, &sentState, sizeof(s)) != 0 || millis() - lastStateSent >= STATE_INTERVAL) {
    sendState();
  }
}

void sendEvent(const LogEvent& event) {
  if (!connected) {
    return;
  }
  JsonDocument doc;
  doc["log_id"] = logId;
  doc["seq"] = event.seq;
  doc["ts"] = nullptr;
  if (event.time) {
    doc["ts"] = event.time;
  }
  doc["type"] = eventText[event.type];
  doc["source"] = sourceText[event.source];
  doc["command_id"] = nullptr;
  const char* command = eventCommand[event.seq % MAX_EVENTS];
  if (command[0]) {
    doc["command_id"] = command;
  }
  doc["flap"] = nullptr;
  if (event.flap) {
    doc["flap"] = event.flap;
  }
  if (event.attempt) {
    doc["attempt"] = event.attempt;
  }
  if (event.reason) {
    doc["reason"] = reasonText[event.reason];
  }
  if (event.type == EVENT_CONFIG_APPLIED || event.type == EVENT_CONFIG_REJECTED) {
    doc["revision"] = event.revision;
  }
  sendJson("event", doc, false);
}

void sendResult(const CommandResult& result) {
  JsonDocument doc;
  doc["id"] = result.id;
  doc["status"] = result.reason ? "rejected" : "accepted";
  doc["reason"] = nullptr;
  if (result.reason) {
    doc["reason"] = reasonText[result.reason];
  }
  sendJson("command/result", doc, false);
}

void brokerConnected() {                                                  // announce the feeder to Home Assistant
  connected = true;
  resendOnAck = true;
  lastResend = millis();
  sendInfo();
  sendSettings();
  sendState();
  lastStateSent = millis() - STATE_INTERVAL + 5000;                       // again after 5 seconds, in case an old state was still on its way
  publish("availability", "online", true);
}

void brokerDisconnected() {
  connected = false;
}

// Settings

bool parseTime(const char* text, uint16_t* minutes) {                     // HH:MM
  if (!text || strlen(text) != 5 || text[2] != ':') {
    return false;
  }
  for (int i = 0; i < 5; i++) {
    if (i != 2 && !isdigit((unsigned char)text[i])) {
      return false;
    }
  }
  int hour = (text[0] - '0') * 10 + text[1] - '0';
  int minute = (text[3] - '0') * 10 + text[4] - '0';
  *minutes = hour * 60 + minute;
  return hour < 24 && minute < 60;
}

Reason parseSettings(JsonObjectConst doc, Settings* candidate) {
  JsonArrayConst times = doc["schedule"];
  for (size_t i = 0; i < times.size(); i++) {
    for (size_t j = 0; j < i; j++) {
      if (times[i] == times[j]) {
        return REASON_INVALID_SCHEDULE;
      }
    }
  }
  if (!doc["enabled"].is<bool>() || !doc["feed_duration_min"].is<int>() || times.size() < 1 || times.size() > MAX_FEEDINGS) {
    return REASON_INVALID;
  }
  int duration = doc["feed_duration_min"];
  if (duration < 1 || duration > 60) {
    return REASON_INVALID;
  }
  candidate->enabled = doc["enabled"];
  candidate->feedDuration = duration;
  candidate->count = times.size();
  for (size_t i = 0; i < times.size(); i++) {
    if (!parseTime(times[i].as<const char*>(), &candidate->schedule[i])) {
      return REASON_INVALID;
    }
  }
  return checkSchedule(*candidate);
}

void rejectSettings(uint32_t revision, Reason reason) {
  if (revision != saved.rejectedRevision || reason != saved.rejectedReason) {
    saved.rejectedRevision = revision;
    saved.rejectedReason = reason;
    logEvent(EVENT_CONFIG_REJECTED, FROM_COMMAND, 0, "", 0, reason, revision);
  }
  sendSettings();
}

void handleSettings(JsonObjectConst doc) {
  if (!doc["revision"].is<uint32_t>() || doc["revision"].as<uint32_t>() == 0) {
    rejectSettings(0, REASON_INVALID);
    return;
  }
  uint32_t revision = doc["revision"];
  if (revision == settings.revision) {
    return;
  }
  if (revision < settings.revision) {
    rejectSettings(revision, REASON_STALE_REVISION);
    return;
  }

  Settings candidate;
  memset(&candidate, 0, sizeof(candidate));
  candidate.revision = revision;
  Reason reason = parseSettings(doc, &candidate);
  if (reason) {
    rejectSettings(revision, reason);
    return;
  }

  settings = candidate;
  saveSettings();
  saved.rejectedRevision = 0;
  saved.rejectedReason = REASON_NONE;
  logEvent(EVENT_CONFIG_APPLIED, FROM_COMMAND, 0, "", 0, REASON_NONE, revision);
  sendSettings();
  rebaseSchedule();
  applyScheduleToFlaps();
}

// Commands

bool validId(const char* id) {
  size_t length = id ? strlen(id) : 0;
  if (length < 8 || length >= ID_LENGTH) {
    return false;
  }
  for (size_t i = 0; i < length; i++) {
    if (!isalnum((unsigned char)id[i]) && id[i] != '-') {
      return false;
    }
  }
  return true;
}

bool validCommand(JsonObjectConst doc, const char* action) {
  bool allFlaps = doc["flap"].isNull();
  int flap = doc["flap"].is<int>() ? doc["flap"].as<int>() : 0;
  if (!doc["expires"].is<uint32_t>() || !action || doc["flap"].isUnbound() || (!allFlaps && flap != 1 && flap != 2)) {
    return false;
  }
  bool feed = strcmp(action, "feed") == 0;
  bool open = strcmp(action, "open") == 0;
  bool reboot = strcmp(action, "reboot") == 0;
  if (!feed && !open && !reboot && strcmp(action, "close") && strcmp(action, "stop") && strcmp(action, "reset_fault")) {
    return false;
  }
  if ((feed || reboot) && !allFlaps) {
    return false;
  }
  if (feed ? !doc["feeding"].is<uint32_t>() : !doc["feeding"].isUnbound()) {
    return false;
  }
  if (!doc["duration_min"].isUnbound()) {
    int duration = doc["duration_min"].is<int>() ? doc["duration_min"].as<int>() : 0;
    return open && duration >= 1 && duration <= 60;
  }
  return true;
}

Reason refuseReason(JsonObjectConst doc, const char* action, int first, int last) {
  uint32_t t = currentTime();
  uint32_t expires = doc["expires"];
  if (strcmp(action, "stop") == 0) {                                      // stopping is always allowed
    return REASON_NONE;
  }
  if (!t) {
    return REASON_NO_TIME;
  }
  if (expires < t || expires > t + MAX_COMMAND_AGE) {
    return REASON_EXPIRED;
  }
  if (strcmp(action, "reboot") == 0) {
    return motors[0].active || motors[1].active ? REASON_BUSY : REASON_NONE;
  }
  if (strcmp(action, "reset_fault") == 0) {
    return emergencyPressed ? REASON_EMERGENCY_STOP : REASON_NONE;
  }
  if (emergencyStopActive()) {
    return REASON_EMERGENCY_STOP;
  }
  if (motors[first].fault && motors[last].fault) {
    return REASON_FAULT;
  }
  if (strcmp(action, "feed") == 0) {
    uint32_t requested = doc["feeding"];
    uint32_t f = nextFeeding(t - settings.feedDuration * 60);
    while (f && f < requested && f <= t + MAX_COMMAND_AGE) {
      f = nextFeeding(f);
    }
    return f == requested && f <= t + MAX_COMMAND_AGE ? REASON_NONE : REASON_UNKNOWN_FEEDING;
  }
  return REASON_NONE;
}

void execute(JsonObjectConst doc, const char* action, const char* id, int first, int last) {
  if (strcmp(action, "feed") == 0) {
    orderFeeding(doc["feeding"], id);

  } else if (strcmp(action, "open") == 0) {
    int duration = doc["duration_min"] | (int)settings.feedDuration;
    for (int i = first; i <= last; i++) {
      if (!motors[i].fault) {
        motors[i].openUntil = currentTime() + duration * 60;
        motors[i].openBySchedule = false;
        startOpening(i, FROM_COMMAND, id);
      }
    }

  } else if (strcmp(action, "close") == 0) {
    for (int i = first; i <= last; i++) {
      if (!motors[i].fault) {
        motors[i].openUntil = 0;
        motors[i].openBySchedule = false;
        startClosing(i, FROM_COMMAND, id);
      }
    }

  } else if (strcmp(action, "stop") == 0) {
    bool stopped[2] = {false, false};
    for (int i = first; i <= last; i++) {                                 // first stop everything, then report
      stopped[i] = stopMotor(i);
    }
    for (int i = first; i <= last; i++) {
      if (stopped[i]) {
        logEvent(EVENT_STOPPED, FROM_COMMAND, i + 1, id, 0, REASON_NONE, 0);
      }
    }
    if (!stopped[0] && !stopped[1]) {
      logEvent(EVENT_STOPPED, FROM_COMMAND, first == last ? first + 1 : 0, id, 0, REASON_NONE, 0);
    }

  } else if (strcmp(action, "reset_fault") == 0) {
    for (int i = first; i <= last; i++) {
      motors[i].fault = FAULT_NONE;
    }
    if (first != last) {
      saved.latched = false;
    }
    logEvent(EVENT_FAULT_RESET, FROM_COMMAND, first == last ? first + 1 : 0, id, 0, REASON_NONE, 0);
    runSchedule();
    for (int i = first; i <= last; i++) {
      moveToRightPosition(i);
    }

  } else {                                                                // reboot
    saveRestart(id);
    saveState();
    publish("availability", "offline", true);
    restartAt = millis() + 1000;                                          // some time to send the messages
    if (restartAt == 0) {
      restartAt = 1;
    }
  }
}

void handleCommand(JsonObjectConst doc) {
  const char* id = doc["id"];
  const char* action = doc["action"];
  if (!validId(id)) {
    return;
  }

  CommandResult result;
  strlcpy(result.id, id, ID_LENGTH);

  if (!validCommand(doc, action)) {
    result.reason = REASON_INVALID;
    sendResult(result);
    return;
  }

  for (int i = 0; i < MAX_RESULTS; i++) {                                 // seen before: same result, do not carry it out again
    if (strcmp(recentResults[i].id, id) == 0) {
      sendResult(recentResults[i]);
      return;
    }
  }

  int flap = doc["flap"] | 0;                                             // 0 = both flaps
  int first = flap ? flap - 1 : 0;
  int last = flap ? flap - 1 : 1;

  result.reason = refuseReason(doc, action, first, last);
  recentResults[nextResult] = result;
  nextResult = (nextResult + 1) % MAX_RESULTS;
  sendResult(result);

  if (!result.reason) {
    execute(doc, action, id, first, last);
  }
}

void handleMessage(const char* topic, const char* text, size_t length, bool retained) {
  if (restartAt) {                                                        // about to restart, start nothing new
    return;
  }
  JsonDocument doc;
  if (length > MAX_MESSAGE || deserializeJson(doc, text, length)) {
    doc.clear();                                                          // unreadable counts as an empty message
  }
  JsonObjectConst content = doc.as<JsonObjectConst>();

  if (strcmp(topic, "config/set") == 0) {
    handleSettings(content);
  } else if (strcmp(topic, "command") == 0 && !retained) {                // never carry out an old, retained command
    handleCommand(content);
  } else if (strcmp(topic, "event/ack") == 0 && content["log_id"].is<const char*>() && content["seq"].is<uint32_t>()) {
    acknowledge(content["log_id"], content["seq"]);
  }
}
