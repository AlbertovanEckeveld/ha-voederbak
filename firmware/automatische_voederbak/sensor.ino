void setupSensors() {                                               // make all sensor GPIOs inputs
  pinMode(SENSOR_MOTOR1_OPEN, INPUT);                               // the PCB has pull-ups for these
  pinMode(SENSOR_MOTOR2_OPEN, INPUT);
  pinMode(EMERGENCY_STOP, INPUT_PULLUP);
}

bool readsSteady(int pin, int level) {                              // measure three times, so an interference pulse of a relay does not count
  for (int i = 0; i < 3; i++) {
    if (digitalRead(pin) != level) {
      return false;
    }
    delay(2);
  }
  return true;
}

bool motor1Open() {                                                 // true if the sensor detects that the flap of motor 1 is open
  return readsSteady(SENSOR_MOTOR1_OPEN, LOW);
}

bool motor2Open() {                                                 // true if the sensor detects that the flap of motor 2 is open
  return readsSteady(SENSOR_MOTOR2_OPEN, LOW);
}

bool motorIsOpen(int i) {                                           // the same, by motor index (0 or 1)
  return i == 0 ? motor1Open() : motor2Open();
}

bool emergencyStopPressed() {
  return readsSteady(EMERGENCY_STOP, EMERGENCY_STOP_ACTIVE);
}
