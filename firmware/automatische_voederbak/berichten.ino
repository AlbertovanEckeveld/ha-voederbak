
// Berichten van en naar Home Assistant, zie protocol/v1/README.md.

const char* const FIRMWARE_VERSIE = "2.0.0";
const size_t MAX_BERICHT = 2048;
const unsigned long STATUS_INTERVAL = 60000;
const uint32_t MAX_VOORUIT = 30;                                          // seconden die een opdracht geldig mag zijn
const int MAX_ANTWOORDEN = 16;

const char* const statusTekst[] = {"closed", "opening", "open", "closing", "stopped", "unknown"};
const char* const zekerheidTekst[] = {"none", "confirmed", "assumed"};
const char* const bronTekst[] = {"schedule", "command", "local", "system"};
const char* const soortTekst[] = {
  "opening", "open_confirmed", "open_failed", "closing", "close_assumed", "stopped", "feeding_missed",
  "emergency_stop_pressed", "emergency_stop_released", "fault_reset", "config_applied", "config_rejected", "boot"
};
const char* const redenTekst[] = {
  "", "power_on", "command", "watchdog", "brownout", "other", "no_time", "emergency_stop", "fault", "power_loss",
  "invalid", "invalid_schedule", "overlap", "stale_revision", "expired", "busy", "unknown_feeding"
};
const char* const resultaatTekst[] = {"", "confirmed", "partial", "failed", "missed"};

Antwoord antwoorden[MAX_ANTWOORDEN];                                      // laatste antwoorden, zodat een opdracht nooit twee keer draait
int volgendAntwoord = 0;

StatusInhoud gestuurdeStatus;
unsigned long laatsteStatus = 0;

void stuur(const char* onderwerp, JsonDocument& doc, bool bewaren) {
  char tekst[MAX_BERICHT];
  size_t lengte = serializeJson(doc, tekst, sizeof(tekst));
  if (lengte > 0 && lengte < sizeof(tekst) - 1) {
    publiceer(onderwerp, tekst, bewaren);
  };
};

void stuurInfo() {
  JsonDocument doc;
  doc["protocol"] = 1;
  doc["id"] = voederbakId();
  doc["model"] = "Voederbak ESP32-C3";
  doc["hw_version"] = "1.0";
  doc["fw_version"] = FIRMWARE_VERSIE;
  doc["timezone"] = "Europe/Amsterdam";
  for (int i = 0; i < 2; i++) {
    JsonObject klep = doc["flaps"].add<JsonObject>();
    klep["id"] = i + 1;
    klep["closed_sensor"] = false;                                        // de dicht sensor ontbreekt
  };
  stuur("info", doc, true);
};

void stuurInstellingen() {
  JsonDocument doc;
  doc["revision"] = instellingen.revisie;
  doc["enabled"] = instellingen.ingeschakeld;
  doc["feed_duration_min"] = instellingen.voerDuur;
  JsonArray schema = doc["schedule"].to<JsonArray>();
  for (int i = 0; i < instellingen.aantalMomenten; i++) {
    char tijd[8];
    snprintf(tijd, sizeof(tijd), "%02d:%02d", instellingen.momenten[i] / 60, instellingen.momenten[i] % 60);
    schema.add(tijd);
  };
  doc["last_rejected"] = nullptr;
  if (toestand.geweigerdReden) {
    JsonObject geweigerd = doc["last_rejected"].to<JsonObject>();
    geweigerd["revision"] = toestand.geweigerdeRevisie;
    geweigerd["reason"] = redenTekst[toestand.geweigerdReden];
  };
  stuur("config/state", doc, true);
};

StatusInhoud huidigeStatus() {
  StatusInhoud s;
  memset(&s, 0, sizeof(s));                                               // ook de opvulbytes, voor memcmp
  s.klok = nuTijd() != 0;
  s.volgende = s.klok ? volgendMoment(nuTijd()) : 0;
  s.laatste = toestand.laatsteVoeding;
  s.resultaat = toestand.laatsteResultaat;
  s.oudste = oudsteSeq();
  s.seq = laatsteSeq;
  s.noodstop = ingedrukt ? 2 : toestand.vergrendeld ? 1 : 0;
  for (int i = 0; i < 2; i++) {
    s.status[i] = motors[i].status;
    s.zekerheid[i] = motors[i].zekerheid;
    s.defect[i] = motors[i].defect;
  };
  return s;
};

void stuurStatus() {
  StatusInhoud s = huidigeStatus();
  gestuurdeStatus = s;
  laatsteStatus = millis();

  JsonDocument doc;
  if (s.klok) {
    doc["ts"] = nuTijd();
  } else {
    doc["ts"] = nullptr;
  };
  doc["time_synced"] = (bool)s.klok;
  doc["emergency_stop"] = s.noodstop == 2 ? "pressed" : s.noodstop == 1 ? "latched" : "released";
  for (int i = 0; i < 2; i++) {
    JsonObject klep = doc["flaps"].add<JsonObject>();
    klep["id"] = i + 1;
    klep["state"] = statusTekst[s.status[i]];
    klep["position_source"] = zekerheidTekst[s.zekerheid[i]];
    klep["fault"] = nullptr;
    if (s.defect[i]) {
      klep["fault"] = "open_timeout";                                     // sluiten kan zonder dicht sensor niet mislukken
    };
  };
  doc["next_feeding"] = nullptr;
  if (s.volgende) {
    doc["next_feeding"] = s.volgende;
  };
  doc["last_feeding"] = nullptr;
  if (s.resultaat) {
    JsonObject laatste = doc["last_feeding"].to<JsonObject>();
    laatste["ts"] = s.laatste;
    laatste["result"] = resultaatTekst[s.resultaat];
  };
  doc["log_id"] = logboekId;
  doc["oldest_seq"] = s.oudste;
  doc["last_seq"] = s.seq;
  doc["uptime_s"] = secondenAan();
  doc["rssi"] = wifiSignaal();
  stuur("state", doc, true);
};

void stuurStatusAlsNodig() {
  StatusInhoud s = huidigeStatus();
  if (memcmp(&s, &gestuurdeStatus, sizeof(s)) != 0 || millis() - laatsteStatus >= STATUS_INTERVAL) {
    stuurStatus();
  };
};

void stuurGebeurtenis(const Gebeurtenis& g) {
  if (!verbonden) {
    return;
  };
  JsonDocument doc;
  doc["log_id"] = logboekId;
  doc["seq"] = g.seq;
  doc["ts"] = nullptr;
  if (g.tijd) {
    doc["ts"] = g.tijd;
  };
  doc["type"] = soortTekst[g.soort];
  doc["source"] = bronTekst[g.bron];
  doc["command_id"] = nullptr;
  const char* opdracht = gebeurtenisOpdracht[g.seq % MAX_GEBEURTENISSEN];
  if (opdracht[0]) {
    doc["command_id"] = opdracht;
  };
  doc["flap"] = nullptr;
  if (g.klep) {
    doc["flap"] = g.klep;
  };
  if (g.poging) {
    doc["attempt"] = g.poging;
  };
  if (g.reden) {
    doc["reason"] = redenTekst[g.reden];
  };
  if (g.soort == CONFIG_APPLIED || g.soort == CONFIG_REJECTED) {
    doc["revision"] = g.revisie;
  };
  stuur("event", doc, false);
};

void stuurAntwoord(const Antwoord& antwoord) {
  JsonDocument doc;
  doc["id"] = antwoord.id;
  doc["status"] = antwoord.reden ? "rejected" : "accepted";
  doc["reason"] = nullptr;
  if (antwoord.reden) {
    doc["reason"] = redenTekst[antwoord.reden];
  };
  stuur("command/result", doc, false);
};

void brokerVerbonden() {                                                  // meld de voederbak aan bij Home Assistant
  verbonden = true;
  herhaalNaBevestiging = true;
  laatsteHerhaling = millis();
  stuurInfo();
  stuurInstellingen();
  stuurStatus();
  laatsteStatus = millis() - STATUS_INTERVAL + 5000;                      // na 5 seconden nog eens, voor als er een oude status onderweg was
  publiceer("availability", "online", true);
};

void brokerVerbroken() {
  verbonden = false;
};

// Instellingen

bool leesMoment(const char* tekst, uint16_t* minuten) {                   // HH:MM
  if (!tekst || strlen(tekst) != 5 || tekst[2] != ':') {
    return false;
  };
  for (int i = 0; i < 5; i++) {
    if (i != 2 && !isdigit((unsigned char)tekst[i])) {
      return false;
    };
  };
  int uur = (tekst[0] - '0') * 10 + tekst[1] - '0';
  int minuut = (tekst[3] - '0') * 10 + tekst[4] - '0';
  *minuten = uur * 60 + minuut;
  return uur < 24 && minuut < 60;
};

Reden leesInstellingen(JsonObjectConst doc, Instellingen* nieuw) {
  JsonArrayConst schema = doc["schedule"];
  for (size_t i = 0; i < schema.size(); i++) {
    for (size_t j = 0; j < i; j++) {
      if (schema[i] == schema[j]) {
        return INVALID_SCHEDULE;
      };
    };
  };
  if (!doc["enabled"].is<bool>() || !doc["feed_duration_min"].is<int>() || schema.size() < 1 || schema.size() > MAX_MOMENTEN) {
    return INVALID;
  };
  int duur = doc["feed_duration_min"];
  if (duur < 1 || duur > 60) {
    return INVALID;
  };
  nieuw->ingeschakeld = doc["enabled"];
  nieuw->voerDuur = duur;
  nieuw->aantalMomenten = schema.size();
  for (size_t i = 0; i < schema.size(); i++) {
    if (!leesMoment(schema[i].as<const char*>(), &nieuw->momenten[i])) {
      return INVALID;
    };
  };
  return controleerSchema(*nieuw);
};

void weigerInstellingen(uint32_t revisie, Reden reden) {
  if (revisie != toestand.geweigerdeRevisie || reden != toestand.geweigerdReden) {
    toestand.geweigerdeRevisie = revisie;
    toestand.geweigerdReden = reden;
    meld(CONFIG_REJECTED, BRON_OPDRACHT, 0, "", 0, reden, revisie);
  };
  stuurInstellingen();
};

void verwerkInstellingen(JsonObjectConst doc) {
  if (!doc["revision"].is<uint32_t>() || doc["revision"].as<uint32_t>() == 0) {
    weigerInstellingen(0, INVALID);
    return;
  };
  uint32_t revisie = doc["revision"];
  if (revisie == instellingen.revisie) {
    return;
  };
  if (revisie < instellingen.revisie) {
    weigerInstellingen(revisie, STALE_REVISION);
    return;
  };

  Instellingen nieuw;
  memset(&nieuw, 0, sizeof(nieuw));
  nieuw.revisie = revisie;
  Reden reden = leesInstellingen(doc, &nieuw);
  if (reden) {
    weigerInstellingen(revisie, reden);
    return;
  };

  instellingen = nieuw;
  bewaarInstellingen();
  toestand.geweigerdeRevisie = 0;
  toestand.geweigerdReden = GEEN_REDEN;
  meld(CONFIG_APPLIED, BRON_OPDRACHT, 0, "", 0, GEEN_REDEN, revisie);
  stuurInstellingen();
  herstelSchema();
  koppelVoedingAanSchema();
};

// Opdrachten

bool geldigId(const char* id) {
  size_t lengte = id ? strlen(id) : 0;
  if (lengte < 8 || lengte >= ID_LENGTE) {
    return false;
  };
  for (size_t i = 0; i < lengte; i++) {
    if (!isalnum((unsigned char)id[i]) && id[i] != '-') {
      return false;
    };
  };
  return true;
};

bool geldigeOpdracht(JsonObjectConst doc, const char* actie) {
  bool alleKleppen = doc["flap"].isNull();
  int klep = doc["flap"].is<int>() ? doc["flap"].as<int>() : 0;
  if (!doc["expires"].is<uint32_t>() || !actie || doc["flap"].isUnbound() || (!alleKleppen && klep != 1 && klep != 2)) {
    return false;
  };
  bool voeren = strcmp(actie, "feed") == 0;
  bool openen = strcmp(actie, "open") == 0;
  bool herstarten = strcmp(actie, "reboot") == 0;
  if (!voeren && !openen && !herstarten && strcmp(actie, "close") && strcmp(actie, "stop") && strcmp(actie, "reset_fault")) {
    return false;
  };
  if ((voeren || herstarten) && !alleKleppen) {
    return false;
  };
  if (voeren ? !doc["feeding"].is<uint32_t>() : !doc["feeding"].isUnbound()) {
    return false;
  };
  if (!doc["duration_min"].isUnbound()) {
    int duur = doc["duration_min"].is<int>() ? doc["duration_min"].as<int>() : 0;
    return openen && duur >= 1 && duur <= 60;
  };
  return true;
};

Reden waaromWeigeren(JsonObjectConst doc, const char* actie, int eerste, int laatste) {
  uint32_t nu = nuTijd();
  uint32_t verloopt = doc["expires"];
  if (strcmp(actie, "stop") == 0) {                                       // stoppen mag altijd
    return GEEN_REDEN;
  };
  if (!nu) {
    return NO_TIME;
  };
  if (verloopt < nu || verloopt > nu + MAX_VOORUIT) {
    return EXPIRED;
  };
  if (strcmp(actie, "reboot") == 0) {
    return motors[0].actief || motors[1].actief ? BUSY : GEEN_REDEN;
  };
  if (strcmp(actie, "reset_fault") == 0) {
    return ingedrukt ? EMERGENCY_STOP : GEEN_REDEN;
  };
  if (noodstopActief()) {
    return EMERGENCY_STOP;
  };
  if (motors[eerste].defect && motors[laatste].defect) {
    return FAULT;
  };
  if (strcmp(actie, "feed") == 0) {
    uint32_t gevraagd = doc["feeding"];
    uint32_t m = volgendMoment(nu - instellingen.voerDuur * 60);
    while (m && m < gevraagd && m <= nu + MAX_VOORUIT) {
      m = volgendMoment(m);
    };
    return m == gevraagd && m <= nu + MAX_VOORUIT ? GEEN_REDEN : UNKNOWN_FEEDING;
  };
  return GEEN_REDEN;
};

void voerUit(JsonObjectConst doc, const char* actie, const char* id, int eerste, int laatste) {
  if (strcmp(actie, "feed") == 0) {
    voerOpdracht(doc["feeding"], id);

  } else if (strcmp(actie, "open") == 0) {
    int duur = doc["duration_min"] | (int)instellingen.voerDuur;
    for (int i = eerste; i <= laatste; i++) {
      if (!motors[i].defect) {
        motors[i].openTot = nuTijd() + duur * 60;
        motors[i].openVolgensSchema = false;
        startOpenen(i, BRON_OPDRACHT, id);
      };
    };

  } else if (strcmp(actie, "close") == 0) {
    for (int i = eerste; i <= laatste; i++) {
      if (!motors[i].defect) {
        motors[i].openTot = 0;
        motors[i].openVolgensSchema = false;
        startSluiten(i, BRON_OPDRACHT, id);
      };
    };

  } else if (strcmp(actie, "stop") == 0) {
    bool gestopt[2] = {false, false};
    for (int i = eerste; i <= laatste; i++) {                             // eerst alles stoppen, daarna pas melden
      gestopt[i] = stopMotor(i);
    };
    for (int i = eerste; i <= laatste; i++) {
      if (gestopt[i]) {
        meld(STOPPED, BRON_OPDRACHT, i + 1, id, 0, GEEN_REDEN, 0);
      };
    };
    if (!gestopt[0] && !gestopt[1]) {
      meld(STOPPED, BRON_OPDRACHT, eerste == laatste ? eerste + 1 : 0, id, 0, GEEN_REDEN, 0);
    };

  } else if (strcmp(actie, "reset_fault") == 0) {
    for (int i = eerste; i <= laatste; i++) {
      motors[i].defect = false;
    };
    if (eerste != laatste) {
      toestand.vergrendeld = false;
    };
    meld(FAULT_RESET, BRON_OPDRACHT, eerste == laatste ? eerste + 1 : 0, id, 0, GEEN_REDEN, 0);
    volgSchema();
    for (int i = eerste; i <= laatste; i++) {
      naarJuisteStand(i);
    };

  } else {                                                                // reboot
    bewaarHerstart(id);
    bewaarToestand();
    publiceer("availability", "offline", true);
    herstartOp = millis() + 1000;                                         // even tijd om de berichten te versturen
    if (herstartOp == 0) {
      herstartOp = 1;
    };
  };
};

void verwerkOpdracht(JsonObjectConst doc) {
  const char* id = doc["id"];
  const char* actie = doc["action"];
  if (!geldigId(id)) {
    return;
  };

  Antwoord antwoord;
  strlcpy(antwoord.id, id, ID_LENGTE);

  if (!geldigeOpdracht(doc, actie)) {
    antwoord.reden = INVALID;
    stuurAntwoord(antwoord);
    return;
  };

  for (int i = 0; i < MAX_ANTWOORDEN; i++) {                              // al eerder gezien: zelfde antwoord, niet nog een keer uitvoeren
    if (strcmp(antwoorden[i].id, id) == 0) {
      stuurAntwoord(antwoorden[i]);
      return;
    };
  };

  int klep = doc["flap"] | 0;                                             // 0 = beide kleppen
  int eerste = klep ? klep - 1 : 0;
  int laatste = klep ? klep - 1 : 1;

  antwoord.reden = waaromWeigeren(doc, actie, eerste, laatste);
  antwoorden[volgendAntwoord] = antwoord;
  volgendAntwoord = (volgendAntwoord + 1) % MAX_ANTWOORDEN;
  stuurAntwoord(antwoord);

  if (!antwoord.reden) {
    voerUit(doc, actie, id, eerste, laatste);
  };
};

void verwerkBericht(const char* onderwerp, const char* tekst, size_t lengte, bool bewaard) {
  JsonDocument doc;
  if (lengte > MAX_BERICHT || deserializeJson(doc, tekst, lengte)) {
    doc.clear();                                                          // onleesbaar telt als leeg bericht
  };
  JsonObjectConst inhoud = doc.as<JsonObjectConst>();

  if (strcmp(onderwerp, "config/set") == 0) {
    verwerkInstellingen(inhoud);
  } else if (strcmp(onderwerp, "command") == 0 && !bewaard) {             // een oude, bewaarde opdracht nooit uitvoeren
    verwerkOpdracht(inhoud);
  } else if (strcmp(onderwerp, "event/ack") == 0 && inhoud["log_id"].is<const char*>() && inhoud["seq"].is<uint32_t>()) {
    bevestig(inhoud["log_id"], inhoud["seq"]);
  };
};
