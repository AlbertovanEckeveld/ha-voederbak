
void setupSensors() {                                               // functie die alle sensor GPIO's als input definieerd
  for (int i = 0; i < 4; i++) {                                     
    pinMode(sensors[i], INPUT);                                     
  };

  pinMode(NOODSTOP, INPUT_PULLUP);

  Serial.println("sensors ingesteld.");
};

//bool motor1Dicht() {                                              // functie die true of false returned als de sensor dedecteerd dat de klep van motor 1 dicht is (wordt niet gebruikt)
//  return digitalRead(SENSOR_MOTOR1_DICHT) == LOW;
//};

bool motor1Open() {                                                 // functie die true of false returned als de sensor dedecteerd dat de klep van motor 1 open is
  return digitalRead(SENSOR_MOTOR1_OPEN) == LOW;
};

//bool motor2Dicht() {                                              // functie die true of false returned als de sensor dedecteerd dat de klep van motor 2 dicht is (wordt niet gebruikt)
//  return digitalRead(SENSOR_MOTOR2_DICHT) == LOW;
//};

bool motor2Open() {                                                 // functie die true of false returned als de sensor dedecteerd dat de klep van motor 2 open is
  return digitalRead(SENSOR_MOTOR2_OPEN) == LOW;
};

bool motorOpen(int i) {                                             // zelfde, met het nummer van de motor (0 of 1)
  return i == 0 ? motor1Open() : motor2Open();
};

bool noodstopIngedrukt() {                                          // drie keer meten, zodat een stoorpuls van een relay niet telt
  for (int i = 0; i < 3; i++) {
    if (digitalRead(NOODSTOP) != NOODSTOP_INGEDRUKT) {
      return false;
    };
    delay(2);
  };
  return true;
};
