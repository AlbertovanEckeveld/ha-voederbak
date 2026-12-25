// What opening and closing have in common, plus the emergency stop.

bool emergencyStopActive() {                                              // pressed, or released but not reset yet
  return emergencyPressed || saved.latched;
}

void relaysOff(int i) {                                                   // the only way a motor is switched off, so the pause is always right

  if (i == 0) {
    switchOffMotor1Opening();
    switchOffMotor1Closing();
  } else {
    switchOffMotor2Opening();
    switchOffMotor2Closing();
  }

  if (motors[i].running) {
    motors[i].running = false;
    motors[i].offSince = millis();
  }
}

void relayOn(int i) {

  if (motors[i].status == FLAP_OPENING) {
    startMotorOpen(i);
  } else {
    startMotorClose(i);
  }

  motors[i].running = true;
  motors[i].startTime = millis();
}

bool runMotor(int i) {                                                    // switch the motor on once it has stood still long enough
  if (!motors[i].running && millis() - motors[i].offSince >= MOTOR_PAUSE) {
    relayOn(i);
  }
  return motors[i].running;
}

void beginAttempt(int i, int attempt) {

  MotorStatus& motor = motors[i];

  motor.attempt = attempt;
  motor.startTime = millis();
  runMotor(i);

  logEvent(motor.status == FLAP_OPENING ? EVENT_OPENING : EVENT_CLOSING, motor.source, i + 1, motor.command, attempt, REASON_NONE, 0);
}

bool startMove(int i, FlapStatus moving, FlapStatus target, Source source, const char* command) {

  MotorStatus& motor = motors[i];

  if (emergencyStopActive() || motor.fault) {
    return false;
  }

  if (motor.active && motor.status == moving) {                           // already moving in the right direction
    if (command[0]) {                                                     // the newest command gets the outcome
      motor.source = source;
      strlcpy(motor.command, command, ID_LENGTH);
    }
    return false;
  }

  if (!motor.active && motor.status == target) {                          // already there, report the outcome at once
    if (command[0]) {
      logEvent(target == FLAP_OPEN ? EVENT_OPEN_CONFIRMED : EVENT_CLOSE_ASSUMED, source, i + 1, command, 1, REASON_NONE, 0);
    }
    return false;
  }

  relaysOff(i);                                                           // when reversing, first stop and wait
  motor.active = true;
  motor.status = moving;
  motor.position = POSITION_NONE;
  motor.source = source;
  strlcpy(motor.command, command, ID_LENGTH);
  beginAttempt(i, 1);
  return true;
}

bool stopMotor(int i) {                                                   // switch the motor off, return if it was moving

  MotorStatus& motor = motors[i];

  relaysOff(i);

  if (!motor.active) {
    return false;
  }

  motor.active = false;
  motor.status = FLAP_STOPPED;
  motor.position = POSITION_NONE;
  return true;
}

void failMotor(int i, Fault fault, EventType event) {                     // stop and block the motor until the fault is reset
  stopMotor(i);
  motors[i].fault = fault;

  Serial.printf("Motor %d faulty\n", i + 1);
  logEvent(event, motors[i].source, i + 1, motors[i].command, motors[i].attempt, REASON_NONE, 0);
}

void checkEmergencyStop() {

  bool pressed = emergencyStopPressed();

  if (pressed == emergencyPressed) {
    return;
  }
  emergencyPressed = pressed;

  if (!pressed) {
    logEvent(EVENT_EMERGENCY_STOP_RELEASED, FROM_LOCAL, 0, "", 0, REASON_NONE, 0);
    return;
  }

  allRelaysOff();                                                         // first switch everything off, then report
  saved.latched = true;
  logEvent(EVENT_EMERGENCY_STOP_PRESSED, FROM_LOCAL, 0, "", 0, REASON_NONE, 0);

  for (int i = 0; i < 2; i++) {
    if (stopMotor(i)) {
      logEvent(EVENT_STOPPED, FROM_LOCAL, i + 1, motors[i].command, 0, REASON_NONE, 0);
    }
  }
}

void readFlapAtBoot(int i) {                                              // find out where the flap is after a restart

  if (motorIsOpen(i)) {
    motors[i].status = FLAP_OPEN;
    motors[i].position = POSITION_CONFIRMED;
  } else if (motors[i].status == FLAP_OPEN) {                             // it was open, but the sensor no longer sees that
    motors[i].status = FLAP_UNKNOWN;
    motors[i].position = POSITION_NONE;
  }
}
