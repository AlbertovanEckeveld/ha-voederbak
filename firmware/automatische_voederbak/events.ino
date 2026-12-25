// History for Home Assistant. Each event is kept until Home Assistant acknowledges it.

const unsigned long RESEND_INTERVAL = 60000;

uint32_t oldestSeq() {                                                    // oldest event that is still kept
  uint32_t oldest = ackedSeq + 1;
  if (lastSeq >= oldest + MAX_EVENTS) {
    oldest = lastSeq - MAX_EVENTS + 1;
  }
  return oldest;
}

void logEvent(EventType type, Source source, int flap, const char* command, int attempt, Reason reason, uint32_t revision) {
  lastSeq++;
  int slot = lastSeq % MAX_EVENTS;
  LogEvent& event = eventLog[slot];
  event.seq = lastSeq;
  event.time = currentTime();
  event.revision = revision;
  event.type = type;
  event.source = source;
  event.flap = flap;
  event.attempt = attempt;
  event.reason = reason;
  strlcpy(eventCommand[slot], command, ID_LENGTH);
  saveEvent(event);
  sendEvent(event);
}

void resendEvents() {
  lastResend = millis();
  for (uint32_t seq = oldestSeq(); seq <= lastSeq; seq++) {
    sendEvent(eventLog[seq % MAX_EVENTS]);
  }
}

void resendIfNeeded() {
  if (oldestSeq() <= lastSeq && millis() - lastResend >= RESEND_INTERVAL) {
    resendEvents();
  }
}

void acknowledge(const char* log, uint32_t seq) {                         // Home Assistant has processed everything up to and including seq
  if (strcmp(log, logId) != 0) {
    return;
  }
  bool resend = resendOnAck || seq <= ackedSeq;
  resendOnAck = false;
  uint32_t acked = max(ackedSeq, min(seq, lastSeq));
  if (acked != ackedSeq) {
    ackedSeq = acked;
    saveAcked();
  }
  if (resend) {
    resendEvents();
  }
}
