void startMotorClose(int i) {                                             // switch on the relay that turns the motor closed
  if (i == 0) {
    switchOnMotor1Closing();
  } else {
    switchOnMotor2Closing();
  }
}

void startClosing(int i, Source source, const char* command) {            // close a flap
  if (startMove(i, FLAP_CLOSING, FLAP_CLOSED, source, command)) {
    Serial.printf("Motor %d closing\n", i + 1);
  }
}

void processClosing(int i) {                                              // guard the closing

  MotorStatus& motor = motors[i];

  if (!motor.active || motor.status != FLAP_CLOSING || !runMotor(i)) {
    return;
  }

  // Stops after a fixed time, because there is no closed sensor
  if (millis() - motor.startTime < CLOSE_TIME[i]) {
    return;
  }

  if (motorIsOpen(i)) {                                                   // still open: the flap did not move, or the sensor is broken
    failMotor(i, FAULT_CLOSE_TIMEOUT, EVENT_CLOSE_FAILED);                // no new attempt, that could wind the rope up the wrong way
    return;
  }

  stopMotor(i);

  motor.status = FLAP_CLOSED;
  motor.position = POSITION_ASSUMED;                                      // not measured

  Serial.printf("Motor %d closed (based on time)\n", i + 1);
  logEvent(EVENT_CLOSE_ASSUMED, motor.source, i + 1, motor.command, motor.attempt, REASON_NONE, 0);
}
