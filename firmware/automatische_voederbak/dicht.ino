
void startMotorDicht(int i) {                                             // zet het relay aan waarmee de motor dicht draait
  if (i == 0) {
    aanzettenMotor1DichtDraaien();
  } else {
    aanzettenMotor2DichtDraaien();
  };
};

void startSluiten(int i, Bron bron, const char* opdracht) {               // functie die een klep laat sluiten

  if (magStarten(i, SLUITEN, GESLOTEN, bron, opdracht)) {
    Serial.printf("Motor %d sluiten\n", i + 1);
    beginPoging(i, SLUITEN, 1, motors[i].actief ? OMKEER_PAUZE : 0);
  };
};

void verwerkSluiten(int i) {                                              // functie die het sluiten bewaakt

  MotorStatus& motor = motors[i];

  if (!motor.actief || motor.status != SLUITEN || !motorDraait(i)) {
    return;
  };

  // Stop automatisch na ingestelde tijd
  if (millis() - motor.startTijd >= SLUITTIJD[i]) {                       // laat de motor zolang dicht draaien zoals aangegeven in SLUITTIJD

    stopMotor(i);

    motor.status = GESLOTEN;
    motor.zekerheid = AANGENOMEN;                                         // niet gemeten, door het gebrek van een sensor

    Serial.printf("Motor %d sluiten voltooid (op basis van tijd)\n", i + 1);
    meld(CLOSE_ASSUMED, motor.bron, i + 1, motor.opdracht, motor.pogingen, GEEN_REDEN, 0);
  };
};
