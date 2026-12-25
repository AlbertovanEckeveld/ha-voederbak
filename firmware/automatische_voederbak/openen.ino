
void startMotorOpen(int i) {                                              // zet het relay aan waarmee de motor open draait
  if (i == 0) {
    aanzettenMotor1OpenDraaien();
  } else {
    aanzettenMotor2OpenDraaien();
  };
};

void startOpenen(int i, Bron bron, const char* opdracht) {                // functie die een klep laat openen

  if (magStarten(i, OPENEN, OPEN, bron, opdracht)) {
    Serial.printf("Motor %d openen\n", i + 1);
    beginPoging(i, OPENEN, 1, motors[i].actief ? OMKEER_PAUZE : 0);
  };
};

void verwerkOpenen(int i) {                                               // functie die het openen bewaakt

  MotorStatus& motor = motors[i];

  if (!motor.actief || motor.status != OPENEN || !motorDraait(i)) {
    return;
  };

  if (motorOpen(i)) {                                                     // de sensor ziet dat de klep open is

    stopMotor(i);

    motor.status = OPEN;
    motor.zekerheid = BEVESTIGD;

    Serial.printf("Motor %d open bevestigd\n", i + 1);
    meld(OPEN_CONFIRMED, motor.bron, i + 1, motor.opdracht, motor.pogingen, GEEN_REDEN, 0);
    meldKlepResultaat(i, true);

    return;
  };

  if (millis() - motor.startTijd >= OPEN_TIMEOUT[i]) {

    if (motor.pogingen < MAX_OPEN_POGINGEN) {

      Serial.printf("Motor %d nieuwe openingspoging\n", i + 1);

      beginPoging(i, OPENEN, motor.pogingen + 1, 0);

    } else {

      stopMotor(i);
      motor.defect = true;

      Serial.printf("Motor %d defect\n", i + 1);
      meld(OPEN_FAILED, motor.bron, i + 1, motor.opdracht, motor.pogingen, GEEN_REDEN, 0);
      meldKlepResultaat(i, false);
    };
  };
};
