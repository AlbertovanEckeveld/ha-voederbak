void startMotorOpen(int i) {                                              // switch on the relay that turns the motor open
  if (i == 0) {
    switchOnMotor1Opening();
  } else {
    switchOnMotor2Opening();
  }
}

void startOpening(int i, Source source, const char* command) {            // open a flap
  if (startMove(i, FLAP_OPENING, FLAP_OPEN, source, command)) {
    Serial.printf("Motor %d opening\n", i + 1);
  }
}

void processOpening(int i) {                                              // guard the opening

  MotorStatus& motor = motors[i];

  if (!motor.active || motor.status != FLAP_OPENING || !runMotor(i)) {
    return;
  }

  if (motorIsOpen(i)) {                                                   // the sensor sees that the flap is open

    stopMotor(i);

    motor.status = FLAP_OPEN;
    motor.position = POSITION_CONFIRMED;

    Serial.printf("Motor %d open confirmed\n", i + 1);
    logEvent(EVENT_OPEN_CONFIRMED, motor.source, i + 1, motor.command, motor.attempt, REASON_NONE, 0);
    setFeedingResult(i, true);

    return;
  }

  if (millis() - motor.startTime >= OPEN_TIMEOUT[i]) {

    if (motor.attempt < MAX_OPEN_ATTEMPTS) {

      Serial.printf("Motor %d new opening attempt\n", i + 1);
      beginAttempt(i, motor.attempt + 1);

    } else {

      failMotor(i, FAULT_OPEN_TIMEOUT, EVENT_OPEN_FAILED);
      setFeedingResult(i, false);
    }
  }
}
