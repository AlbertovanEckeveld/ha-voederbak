
// Wat openen en sluiten gemeen hebben, plus de noodstop.

bool noodstopActief() {                                                   // ingedrukt, of nog niet opgeheven na het loslaten
  return ingedrukt || toestand.vergrendeld;
};

bool magStarten(int i, KlepStatus bezig, KlepStatus klaar, Bron bron, const char* opdracht) {

  MotorStatus& motor = motors[i];

  if (noodstopActief() || motor.defect) {
    return false;
  };

  if (motor.actief && motor.status == bezig) {                            // draait al de goede kant op
    if (opdracht[0]) {                                                    // de nieuwste opdracht krijgt de uitkomst
      motor.bron = bron;
      strlcpy(motor.opdracht, opdracht, ID_LENGTE);
    };
    return false;
  };

  if (!motor.actief && motor.status == klaar) {                           // staat al goed, meld meteen de uitkomst
    if (opdracht[0]) {
      meld(klaar == OPEN ? OPEN_CONFIRMED : CLOSE_ASSUMED, bron, i + 1, opdracht, 1, GEEN_REDEN, 0);
    };
    return false;
  };

  motor.bron = bron;
  strlcpy(motor.opdracht, opdracht, ID_LENGTE);
  return true;
};

void relayUit(int i) {
  if (i == 0) {
    uitzettenMotor1OpenDraaien();
    uitzettenMotor1DichtDraaien();
  } else {
    UitzettenMotor2OpenDraaien();
    uitzettenMotor2DichtDraaien();
  };
};

void relayAan(int i) {
  if (motors[i].status == OPENEN) {
    startMotorOpen(i);
  } else {
    startMotorDicht(i);
  };
};

void beginPoging(int i, KlepStatus bezig, int poging, unsigned long pauze) {

  MotorStatus& motor = motors[i];

  motor.actief = true;
  motor.status = bezig;
  motor.zekerheid = GEEN_POSITIE;
  motor.pogingen = poging;
  motor.startTijd = millis() + pauze;                                     // na de pauze begint de looptijd
  motor.draait = pauze == 0;

  if (motor.draait) {
    relayAan(i);
  } else {
    relayUit(i);
  };

  meld(bezig == OPENEN ? OPENING : CLOSING, motor.bron, i + 1, motor.opdracht, poging, GEEN_REDEN, 0);
};

bool motorDraait(int i) {                                                 // zet de motor aan na de pauze bij het omkeren

  MotorStatus& motor = motors[i];

  if (!motor.draait && (int32_t)(millis() - motor.startTijd) >= 0) {
    motor.draait = true;
    motor.startTijd = millis();
    relayAan(i);
  };
  return motor.draait;
};

bool stopMotor(int i) {                                                   // zet de motor uit, return of hij bezig was

  MotorStatus& motor = motors[i];

  relayUit(i);

  if (!motor.actief) {
    return false;
  };

  motor.actief = false;
  motor.draait = false;
  motor.status = GESTOPT;
  motor.zekerheid = GEEN_POSITIE;
  return true;
};

void controleerNoodstop() {

  bool nu = noodstopIngedrukt();

  if (nu == ingedrukt) {
    return;
  };
  ingedrukt = nu;

  if (!nu) {
    meld(EMERGENCY_STOP_RELEASED, BRON_LOKAAL, 0, "", 0, GEEN_REDEN, 0);
    return;
  };

  allRelaysOff();                                                         // eerst alles uit, daarna pas melden
  toestand.vergrendeld = true;
  meld(EMERGENCY_STOP_PRESSED, BRON_LOKAAL, 0, "", 0, GEEN_REDEN, 0);

  for (int i = 0; i < 2; i++) {
    if (stopMotor(i)) {
      meld(STOPPED, BRON_LOKAAL, i + 1, motors[i].opdracht, 0, GEEN_REDEN, 0);
    };
  };
};

void leesKlepBijStart(int i) {                                            // bepaal na een herstart waar de klep staat

  if (motorOpen(i)) {
    motors[i].status = OPEN;
    motors[i].zekerheid = BEVESTIGD;
  } else if (motors[i].status == OPEN) {                                  // hij was open, maar de sensor ziet dat niet meer
    motors[i].status = ONBEKEND;
    motors[i].zekerheid = GEEN_POSITIE;
  };
};
