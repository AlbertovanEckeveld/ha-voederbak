const uint32_t MIN_GAP = 5;                                             // minutes between two feedings
const uint32_t FEED_GRACE = 30;                                         // seconds: without a command by then, the feeder starts by itself
const uint32_t MISSED_LOOKBACK = 24UL * 60 * 60;                        // report missed feedings up to 24 hours back
const unsigned long CLOCK_GRACE = 60000;                                // after 60 seconds without a clock, an open flap closes

uint32_t orderedFeeding = 0;                                            // feeding that Home Assistant asked for
char orderedId[ID_LENGTH] = "";
bool clockWasSet = false;
bool bootSettled = false;

uint32_t nextFeeding(uint32_t after) {                                  // first feeding after a moment, 0 = none

  if (!settings.enabled) {
    return 0;
  }

  for (long day = dayOf(after); day <= dayOf(after) + 2; day++) {
    for (int i = 0; i < settings.count; i++) {                          // loop over the schedule
      uint32_t start = makeTime(day, settings.schedule[i]);
      if (start > after) {
        return start;
      }
    }
  }
  return 0;
}

uint32_t currentFeeding() {                                             // start of the feeding that should be going on now, 0 = none
  uint32_t t = currentTime();
  uint32_t current = 0;
  for (uint32_t f = nextFeeding(t - settings.feedDuration * 60); f && f <= t; f = nextFeeding(f)) {
    current = f;
  }
  return current;
}

Reason checkSchedule(const Settings& candidate) {                       // rules that the feeder guards itself
  for (int i = 1; i < candidate.count; i++) {
    if (candidate.schedule[i] <= candidate.schedule[i - 1]) {
      return REASON_INVALID_SCHEDULE;
    }
  }
  for (int i = 0; i < candidate.count; i++) {
    bool last = i == candidate.count - 1;
    uint32_t next = last ? candidate.schedule[0] + 24 * 60 : candidate.schedule[i + 1];
    if (next - candidate.schedule[i] < candidate.feedDuration + MIN_GAP) {
      return REASON_OVERLAP;
    }
  }
  return REASON_NONE;
}

void rebaseSchedule() {                                                 // forget old feedings, except one that is going on now
  uint32_t t = currentTime();
  saved.blockedFeeding = 0;
  if (!t) {
    saved.checkedUntil = 0;
    return;
  }
  uint32_t current = currentFeeding();
  saved.checkedUntil = current && current != saved.lastStarted ? current - 1 : t;
}

void applyScheduleToFlaps() {                                           // after new settings: must open flaps stay open
  uint32_t t = currentTime();
  if (!t) {
    return;
  }
  uint32_t current = currentFeeding();
  uint32_t end = current ? current + settings.feedDuration * 60 : 0;
  for (int i = 0; i < 2; i++) {
    if (!motors[i].openUntil) {
      continue;
    }
    if (!settings.enabled) {
      motors[i].openUntil = t;
    } else if (motors[i].openBySchedule) {
      motors[i].openUntil = current ? end : t;
    }
  }
  if (saved.feeding.active && current) {
    saved.feeding.end = end;
  }
}

bool mustBeOpen(int i) {                                                // returns if the flap should be open
  return currentTime() && currentTime() < motors[i].openUntil;
}

void moveToRightPosition(int i) {
  if (mustBeOpen(i)) {
    startOpening(i, FROM_SYSTEM, "");
  } else {
    startClosing(i, FROM_SYSTEM, "");
  }
}

void startFeeding(uint32_t start, Source source, const char* command) {
  uint32_t end = start + settings.feedDuration * 60;

  saved.blockedFeeding = 0;
  saved.lastStarted = start;
  saved.feeding = {true, start, end, {-1, -1}};

  for (int i = 0; i < 2; i++) {
    motors[i].openUntil = max(motors[i].openUntil, end);
    motors[i].openBySchedule = true;
    if (motors[i].fault) {
      setFeedingResult(i, false);
    } else if (motors[i].status == FLAP_OPEN) {
      setFeedingResult(i, true);
    } else {
      startOpening(i, source, command);
    }
  }
}

void setFeedingResult(int i, bool opened) {
  if (saved.feeding.active) {
    saved.feeding.opened[i] = opened;
  }
}

void finishFeeding() {                                                  // decide the result once both flaps are done
  Feeding& feeding = saved.feeding;
  if (!feeding.active) {
    return;
  }
  bool busy = feeding.opened[0] < 0 || feeding.opened[1] < 0;
  if (busy && !(currentTime() && currentTime() >= feeding.end)) {
    return;
  }
  int opened = (feeding.opened[0] == 1) + (feeding.opened[1] == 1);
  saved.lastFeeding = feeding.start;
  saved.lastResult = opened == 2 ? RESULT_CONFIRMED : opened == 1 ? RESULT_PARTIAL : RESULT_FAILED;
  feeding.active = false;
}

void missFeeding(uint32_t start) {
  uint32_t bootedAt = currentTime() - uptimeSeconds();
  Reason reason = start + settings.feedDuration * 60 <= bootedAt ? REASON_POWER_LOSS : REASON_NO_TIME;
  if (saved.blockedFeeding == start) {
    reason = (Reason)saved.blockedReason;
  }
  saved.blockedFeeding = 0;
  saved.lastFeeding = start;
  saved.lastResult = RESULT_MISSED;
  logEvent(EVENT_FEEDING_MISSED, FROM_SCHEDULE, 0, "", 0, reason, 0);
}

void runSchedule() {
  uint32_t t = currentTime();
  if (!t || !saved.checkedUntil) {
    return;
  }

  uint32_t from = max(saved.checkedUntil, t - MISSED_LOOKBACK);
  for (uint32_t f = nextFeeding(from); f && f <= t; f = nextFeeding(f)) {

    if (t >= f + settings.feedDuration * 60) {                          // completely over
      missFeeding(f);
    } else if (emergencyStopActive() || (motors[0].fault && motors[1].fault)) {
      saved.blockedFeeding = f;
      saved.blockedReason = emergencyStopActive() ? REASON_EMERGENCY_STOP : REASON_FAULT;
      return;
    } else if (orderedFeeding == f) {                                   // Home Assistant gave the command
      startFeeding(f, FROM_COMMAND, orderedId);
    } else if (connected && t < f + FEED_GRACE) {                       // give Home Assistant some time
      return;
    } else {                                                            // no connection or no command: feed by itself
      startFeeding(f, FROM_SCHEDULE, "");
    }
    saved.checkedUntil = f;
  }
}

void orderFeeding(uint32_t feeding, const char* id) {                   // a feeding that has already started does not start again
  orderedFeeding = feeding;
  strlcpy(orderedId, id, ID_LENGTH);
  runSchedule();
}

void closeAfterFeeding() {
  uint32_t t = currentTime();
  if (!t || emergencyStopActive()) {
    return;
  }
  for (int i = 0; i < 2; i++) {
    if (!motors[i].openUntil || t < motors[i].openUntil || motors[i].fault) {
      continue;
    }
    Source source = motors[i].openBySchedule ? FROM_SCHEDULE : FROM_SYSTEM;
    motors[i].openUntil = 0;
    motors[i].openBySchedule = false;
    startClosing(i, source, "");
  }
}

void feederLogic() {                                                    // feeder logic, called from the loop

  for (int i = 0; i < 2; i++) {
    processOpening(i);
    processClosing(i);
  }

  bool clockJustSet = currentTime() && !clockWasSet;
  clockWasSet = currentTime() != 0;

  if (clockJustSet && !saved.checkedUntil) {
    rebaseSchedule();
  }
  runSchedule();

  if (clockJustSet || (!bootSettled && millis() >= CLOCK_GRACE)) {
    bootSettled = true;
    for (int i = 0; i < 2; i++) {
      moveToRightPosition(i);
    }
  }

  closeAfterFeeding();
  finishFeeding();
}
