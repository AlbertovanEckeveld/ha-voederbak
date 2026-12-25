
const uint32_t MIN_TUSSENTIJD = 5;                                      // minuten tussen twee voerbeurten
const uint32_t WACHT_OP_HA = 30;                                        // seconden: komt er geen opdracht, dan voert de voederbak zelf
const uint32_t GEMIST_TERUGKIJKEN = 24UL * 60 * 60;                     // gemiste voerbeurten tot 24 uur terug melden
const unsigned long WACHT_OP_KLOK = 60000;                              // na 60 seconden zonder klok gaat een open klep dicht

uint32_t opdrachtMoment = 0;                                            // voermoment waarvoor Home Assistant opdracht gaf
char opdrachtId[ID_LENGTE] = "";
bool klokStondGelijk = false;
bool startAfgerond = false;

uint32_t volgendMoment(uint32_t na) {                                   // eerste voermoment na een tijdstip, 0 = geen

  if (!instellingen.ingeschakeld) {
    return 0;
  };

  for (long dag = dagVan(na); dag <= dagVan(na) + 2; dag++) {
    for (int i = 0; i < instellingen.aantalMomenten; i++) {             // loop door het schema heen
      uint32_t start = maakTijd(dag, instellingen.momenten[i]);
      if (start > na) {
        return start;
      };
    };
  };
  return 0;
};

uint32_t huidigMoment() {                                               // start van het voermoment dat nu bezig is, 0 = geen
  uint32_t nu = nuTijd();
  uint32_t laatste = 0;
  for (uint32_t m = volgendMoment(nu - instellingen.voerDuur * 60); m && m <= nu; m = volgendMoment(m)) {
    laatste = m;
  };
  return laatste;
};

Reden controleerSchema(const Instellingen& nieuw) {                     // regels die de voederbak zelf bewaakt
  for (int i = 1; i < nieuw.aantalMomenten; i++) {
    if (nieuw.momenten[i] <= nieuw.momenten[i - 1]) {
      return INVALID_SCHEDULE;
    };
  };
  for (int i = 0; i < nieuw.aantalMomenten; i++) {
    bool laatste = i == nieuw.aantalMomenten - 1;
    uint32_t volgende = laatste ? nieuw.momenten[0] + 24 * 60 : nieuw.momenten[i + 1];
    if (volgende - nieuw.momenten[i] < nieuw.voerDuur + MIN_TUSSENTIJD) {
      return OVERLAP;
    };
  };
  return GEEN_REDEN;
};

void herstelSchema() {                                                  // vergeet oude voermomenten, behalve als er nu een bezig is
  uint32_t nu = nuTijd();
  toestand.geblokkeerdMoment = 0;
  if (!nu) {
    toestand.gecontroleerdTot = 0;
    return;
  };
  uint32_t bezig = huidigMoment();
  toestand.gecontroleerdTot = bezig && bezig != toestand.laatstGestart ? bezig - 1 : nu;
};

void koppelVoedingAanSchema() {                                         // na gewijzigde instellingen: moeten open kleppen open blijven
  uint32_t nu = nuTijd();
  if (!nu) {
    return;
  };
  uint32_t bezig = huidigMoment();
  uint32_t einde = bezig ? bezig + instellingen.voerDuur * 60 : 0;
  for (int i = 0; i < 2; i++) {
    if (!motors[i].openTot) {
      continue;
    };
    if (!instellingen.ingeschakeld) {
      motors[i].openTot = nu;
    } else if (motors[i].openVolgensSchema) {
      motors[i].openTot = bezig ? einde : nu;
    };
  };
  if (toestand.voeding.actief && bezig) {
    toestand.voeding.einde = einde;
  };
};

bool moetOpenZijn(int i) {                                              // functie die een boolean returnt of de klep open zou moeten zijn
  return nuTijd() && nuTijd() < motors[i].openTot;
};

void naarJuisteStand(int i) {
  if (moetOpenZijn(i)) {
    startOpenen(i, BRON_SYSTEEM, "");
  } else {
    startSluiten(i, BRON_SYSTEEM, "");
  };
};

void startVoeding(uint32_t start, Bron bron, const char* opdracht) {
  uint32_t einde = start + instellingen.voerDuur * 60;

  toestand.geblokkeerdMoment = 0;
  toestand.laatstGestart = start;
  toestand.voeding = {true, start, einde, {-1, -1}};

  for (int i = 0; i < 2; i++) {
    motors[i].openTot = max(motors[i].openTot, einde);
    motors[i].openVolgensSchema = true;
    if (motors[i].defect) {
      meldKlepResultaat(i, false);
    } else if (motors[i].status == OPEN) {
      meldKlepResultaat(i, true);
    } else {
      startOpenen(i, bron, opdracht);
    };
  };
};

void meldKlepResultaat(int i, bool gelukt) {
  if (toestand.voeding.actief) {
    toestand.voeding.gelukt[i] = gelukt;
  };
};

void rondVoedingAf() {                                                  // bepaal het resultaat zodra beide kleppen klaar zijn
  Voeding& voeding = toestand.voeding;
  if (!voeding.actief) {
    return;
  };
  bool bezig = voeding.gelukt[0] < 0 || voeding.gelukt[1] < 0;
  if (bezig && !(nuTijd() && nuTijd() >= voeding.einde)) {
    return;
  };
  int gelukt = (voeding.gelukt[0] == 1) + (voeding.gelukt[1] == 1);
  toestand.laatsteVoeding = voeding.start;
  toestand.laatsteResultaat = gelukt == 2 ? CONFIRMED : gelukt == 1 ? PARTIAL : FAILED;
  voeding.actief = false;
};

void meldGemist(uint32_t start) {
  uint32_t opgestart = nuTijd() - secondenAan();
  Reden reden = start + instellingen.voerDuur * 60 <= opgestart ? POWER_LOSS : NO_TIME;
  if (toestand.geblokkeerdMoment == start) {
    reden = (Reden)toestand.geblokkeerdReden;
  };
  toestand.geblokkeerdMoment = 0;
  toestand.laatsteVoeding = start;
  toestand.laatsteResultaat = MISSED;
  meld(FEEDING_MISSED, BRON_SCHEMA, 0, "", 0, reden, 0);
};

void volgSchema() {
  uint32_t nu = nuTijd();
  if (!nu || !toestand.gecontroleerdTot) {
    return;
  };

  uint32_t vanaf = max(toestand.gecontroleerdTot, nu - GEMIST_TERUGKIJKEN);
  for (uint32_t m = volgendMoment(vanaf); m && m <= nu; m = volgendMoment(m)) {

    if (nu >= m + instellingen.voerDuur * 60) {                         // helemaal voorbij
      meldGemist(m);
    } else if (noodstopActief() || (motors[0].defect && motors[1].defect)) {
      toestand.geblokkeerdMoment = m;
      toestand.geblokkeerdReden = noodstopActief() ? EMERGENCY_STOP : FAULT;
      return;
    } else if (opdrachtMoment == m) {                                   // Home Assistant gaf de opdracht
      startVoeding(m, BRON_OPDRACHT, opdrachtId);
    } else if (verbonden && nu < m + WACHT_OP_HA) {                     // geef Home Assistant even de tijd
      return;
    } else {                                                            // geen verbinding of geen opdracht: zelf voeren
      startVoeding(m, BRON_SCHEMA, "");
    };
    toestand.gecontroleerdTot = m;
  };
};

void voerOpdracht(uint32_t moment, const char* id) {                    // een al gestart voermoment start niet nog een keer
  opdrachtMoment = moment;
  strlcpy(opdrachtId, id, ID_LENGTE);
  volgSchema();
};

void sluitNaVoerduur() {
  uint32_t nu = nuTijd();
  if (!nu || noodstopActief()) {
    return;
  };
  for (int i = 0; i < 2; i++) {
    if (!motors[i].openTot || nu < motors[i].openTot || motors[i].defect) {
      continue;
    };
    Bron bron = motors[i].openVolgensSchema ? BRON_SCHEMA : BRON_SYSTEEM;
    motors[i].openTot = 0;
    motors[i].openVolgensSchema = false;
    startSluiten(i, bron, "");
  };
};

void voederbakLogica() {                                                // voederbak logica die gebruikt wordt in de loop functie

  controleerNoodstop();

  for (int i = 0; i < 2; i++) {
    verwerkOpenen(i);                                                   // handel de openen cyclus af
    verwerkSluiten(i);                                                  // handel de sluiten cyclus af
  };

  bool netGelijkgezet = nuTijd() && !klokStondGelijk;
  klokStondGelijk = nuTijd() != 0;

  if (netGelijkgezet && !toestand.gecontroleerdTot) {
    herstelSchema();
  };
  volgSchema();

  if (netGelijkgezet || (!startAfgerond && millis() >= WACHT_OP_KLOK)) {
    startAfgerond = true;
    for (int i = 0; i < 2; i++) {
      naarJuisteStand(i);
    };
  };

  sluitNaVoerduur();
  rondVoedingAf();
}
