
// Flash-opslag. Er wordt alleen geschreven als er iets is veranderd.

#include <Preferences.h>
#include <esp_system.h>

Preferences opslag;
Toestand bewaardeToestand;

void laadOpslag() {
  opslag.begin("voederbak", false);

  opslag.getBytes("instellingen", &instellingen, sizeof(instellingen));
  bool bekend = opslag.getBytes("toestand", &toestand, sizeof(toestand)) == sizeof(toestand);

  if (opslag.getString("logboek", logboekId, sizeof(logboekId)) == 0) {   // eerste start, of het flash is gewist
    snprintf(logboekId, sizeof(logboekId), "%08lx", (unsigned long)esp_random());
    opslag.putString("logboek", logboekId);
  };

  bevestigdSeq = opslag.getUInt("bevestigd", 0);
  laatsteSeq = bevestigdSeq;
  for (int i = 0; i < MAX_GEBEURTENISSEN; i++) {
    char naam[16];
    snprintf(naam, sizeof(naam), "g%d", i);
    if (opslag.isKey(naam) && opslag.getBytes(naam, &gebeurtenissen[i], sizeof(Gebeurtenis)) == sizeof(Gebeurtenis)) {
      laatsteSeq = max(laatsteSeq, gebeurtenissen[i].seq);
    };
  };

  char opdracht[ID_LENGTE];
  Reden reden = leesHerstart(opdracht);

  if (reden == POWER_ON) {                                                // alleen een stroomonderbreking heft storingen op
    toestand.vergrendeld = false;
  };

  for (int i = 0; i < 2; i++) {
    MotorStatus& motor = motors[i];
    motor.status = bekend ? (KlepStatus)toestand.status[i] : ONBEKEND;
    motor.zekerheid = bekend ? (Zekerheid)toestand.zekerheid[i] : GEEN_POSITIE;
    motor.defect = toestand.defect[i] && reden != POWER_ON;
    motor.openTot = toestand.openTot[i];
    motor.openVolgensSchema = toestand.openVolgensSchema[i];
    leesKlepBijStart(i);
  };

  meld(BOOT, reden == COMMAND ? BRON_OPDRACHT : BRON_SYSTEEM, 0, opdracht, 0, reden, 0);
};

void bewaarToestand() {
  for (int i = 0; i < 2; i++) {
    MotorStatus& motor = motors[i];                                       // tijdens het draaien is de stand na stroomuitval onbekend
    toestand.status[i] = motor.actief ? ONBEKEND : motor.status;
    toestand.zekerheid[i] = motor.actief ? GEEN_POSITIE : motor.zekerheid;
    toestand.defect[i] = motor.defect;
    toestand.openTot[i] = motor.openTot;
    toestand.openVolgensSchema[i] = motor.openVolgensSchema;
  };
  if (memcmp(&toestand, &bewaardeToestand, sizeof(toestand)) != 0) {
    opslag.putBytes("toestand", &toestand, sizeof(toestand));
    memcpy(&bewaardeToestand, &toestand, sizeof(toestand));
  };
};

void bewaarInstellingen() {
  opslag.putBytes("instellingen", &instellingen, sizeof(instellingen));
};

void bewaarGebeurtenis(const Gebeurtenis& g) {
  char naam[16];
  snprintf(naam, sizeof(naam), "g%d", (int)(g.seq % MAX_GEBEURTENISSEN));
  opslag.putBytes(naam, &g, sizeof(g));
};

void bewaarBevestigd() {
  opslag.putUInt("bevestigd", bevestigdSeq);
};

void bewaarHerstart(const char* id) {                                     // onthoud welke opdracht de herstart vroeg
  opslag.putString("herstart", id);
};

Reden leesHerstart(char* id) {                                            // waarom is de voederbak gestart
  id[0] = 0;
  if (opslag.isKey("herstart")) {
    opslag.getString("herstart", id, ID_LENGTE);
    opslag.remove("herstart");
  };

  switch (esp_reset_reason()) {
    case ESP_RST_POWERON:
      id[0] = 0;
      return POWER_ON;
    case ESP_RST_SW:
      return id[0] ? COMMAND : OTHER;
    case ESP_RST_PANIC:
    case ESP_RST_INT_WDT:
    case ESP_RST_TASK_WDT:
    case ESP_RST_WDT:
      id[0] = 0;
      return WATCHDOG;
    case ESP_RST_BROWNOUT:
      id[0] = 0;
      return BROWNOUT;
    default:
      id[0] = 0;
      return OTHER;
  };
};
