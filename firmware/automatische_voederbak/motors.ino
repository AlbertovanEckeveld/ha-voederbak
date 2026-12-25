// The relays. Only the four switchOn functions switch a relay on, and each first switches off the opposite direction.

void allRelaysOff() {                                                           // switch all relays off
  for (int i = 0; i < 4; i++) {                                                 // loop over all 4 relays
    digitalWrite(relays[i], LOW);                                               // LOW = no power to the motor
  }
}

void setupMotors() {                                                            // make the GPIOs of all motors outputs
  for (int i = 0; i < 4; i++) {
    pinMode(relays[i], OUTPUT);
  }

  allRelaysOff();                                                               // and switch them off at once, so the motors get no power
}

void switchOffMotor1Closing() {
  digitalWrite(MOTOR1_1, LOW);                                                  // MOTOR 1 = relay 1 | turning closed off
}

void switchOffMotor1Opening() {
  digitalWrite(MOTOR1_2, LOW);                                                  // MOTOR 1 = relay 2 | turning open off
}

void switchOffMotor2Closing() {
  digitalWrite(MOTOR2_1, LOW);                                                  // MOTOR 2 = relay 1 | turning closed off
}

void switchOffMotor2Opening() {
  digitalWrite(MOTOR2_2, LOW);                                                  // MOTOR 2 = relay 2 | turning open off
}

void switchOnMotor1Closing() {
  switchOffMotor1Opening();                                                     // make sure the relay that opens motor 1 is off
  digitalWrite(MOTOR1_1, HIGH);                                                 // MOTOR 1 = relay 1 | turn closed
}

void switchOnMotor1Opening() {
  switchOffMotor1Closing();                                                     // make sure the relay that closes motor 1 is off
  digitalWrite(MOTOR1_2, HIGH);                                                 // MOTOR 1 = relay 2 | turn open
}

void switchOnMotor2Closing() {
  switchOffMotor2Opening();                                                     // make sure the relay that opens motor 2 is off
  digitalWrite(MOTOR2_1, HIGH);                                                 // MOTOR 2 = relay 1 | turn closed
}

void switchOnMotor2Opening() {
  switchOffMotor2Closing();                                                     // make sure the relay that closes motor 2 is off
  digitalWrite(MOTOR2_2, HIGH);                                                 // MOTOR 2 = relay 2 | turn open
}
