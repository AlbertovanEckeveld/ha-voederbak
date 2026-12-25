/*
 * Gedeelde types en functies van de voederbak.
 */
#pragma once

#include <Arduino.h>
#include <ArduinoJson.h>

enum KlepStatus : uint8_t {                       // alle statusen die een klep kan hebben
  GESLOTEN,
  OPENEN,
  OPEN,
  SLUITEN,
  GESTOPT,                                        // gestopt tussen open en dicht
  ONBEKEND                                        // bijvoorbeeld na stroomuitval tijdens het draaien
};

enum Zekerheid : uint8_t {                        // hoe zeker is de positie van de klep
  GEEN_POSITIE,
  BEVESTIGD,                                      // gemeten met een sensor
  AANGENOMEN                                      // op basis van de looptijd
};

enum Bron : uint8_t {                             // wie heeft de beweging gestart
  BRON_SCHEMA,
  BRON_OPDRACHT,
  BRON_LOKAAL,
  BRON_SYSTEEM
};

enum Soort : uint8_t {                            // soorten gebeurtenissen, zelfde volgorde als soortTekst
  OPENING, OPEN_CONFIRMED, OPEN_FAILED, CLOSING, CLOSE_ASSUMED, STOPPED, FEEDING_MISSED,
  EMERGENCY_STOP_PRESSED, EMERGENCY_STOP_RELEASED, FAULT_RESET, CONFIG_APPLIED, CONFIG_REJECTED, BOOT
};

enum Reden : uint8_t {                            // redenen in berichten, zelfde volgorde als redenTekst
  GEEN_REDEN, POWER_ON, COMMAND, WATCHDOG, BROWNOUT, OTHER, NO_TIME, EMERGENCY_STOP, FAULT, POWER_LOSS,
  INVALID, INVALID_SCHEDULE, OVERLAP, STALE_REVISION, EXPIRED, BUSY, UNKNOWN_FEEDING
};

enum Resultaat : uint8_t { GEEN_RESULTAAT, CONFIRMED, PARTIAL, FAILED, MISSED };

const int ID_LENGTE = 37;                         // langste id van een opdracht, plus afsluitende nul
const int MAX_MOMENTEN = 24;                      // maximaal aantal voermomenten per dag

struct MotorStatus {                              // de statusen die een motor kan hebben
  KlepStatus status;
  Zekerheid zekerheid;
  bool actief;                                    // er is een beweging bezig
  bool draait;                                    // het relay is aan (na de pauze bij omkeren)
  bool defect;
  int pogingen;
  unsigned long startTijd;
  uint32_t openTot;                               // tot wanneer de klep open moet zijn, 0 = dicht
  bool openVolgensSchema;                         // openTot hoort bij een voermoment
  Bron bron;
  char opdracht[ID_LENGTE];                       // id van de opdracht die de beweging startte
};

struct Instellingen {                             // instellingen uit Home Assistant
  uint32_t revisie;
  bool ingeschakeld;
  uint8_t voerDuur;                               // minuten
  uint8_t aantalMomenten;
  uint16_t momenten[MAX_MOMENTEN];                // minuten na middernacht
};

struct Voeding {                                  // de voerbeurt die bezig is
  bool actief;
  uint32_t start;
  uint32_t einde;
  int8_t gelukt[2];                               // per klep: -1 = nog bezig, 0 = mislukt, 1 = open
};

struct Gebeurtenis {                              // een regel in de geschiedenis (16 bytes, zie opslag.ino)
  uint32_t seq;
  uint32_t tijd;                                  // 0 = klok stond niet gelijk
  uint32_t revisie;
  uint8_t soort : 4;
  uint8_t bron : 4;
  uint8_t klep;                                   // 0 = hele voederbak
  uint8_t poging;
  uint8_t reden;
};

struct Toestand {                                 // alles wat een herstart moet overleven
  uint32_t gecontroleerdTot;                      // voermomenten tot hier zijn afgehandeld, 0 = onbekend
  uint32_t laatstGestart;
  uint32_t geblokkeerdMoment;
  uint32_t laatsteVoeding;
  uint32_t geweigerdeRevisie;
  uint32_t openTot[2];
  Voeding voeding;
  uint8_t status[2];
  uint8_t zekerheid[2];
  bool defect[2];
  bool openVolgensSchema[2];
  bool vergrendeld;
  uint8_t geblokkeerdReden;
  uint8_t laatsteResultaat;
  uint8_t geweigerdReden;
};

struct Antwoord {                                 // antwoord op een opdracht
  char id[ID_LENGTE];
  Reden reden;
};

struct StatusInhoud {                             // verandert hier iets, dan gaat er een nieuwe status uit
  uint32_t volgende, laatste, oudste, seq;
  uint8_t status[2], zekerheid[2], defect[2];
  uint8_t noodstop, klok, resultaat;
};

struct NetwerkBericht {
  char* onderwerp;                                                        // leeg bij verbonden en verbroken
  char* tekst;
  size_t lengte;
  bool bewaard;
  bool verbonden;
};

// aansturing_logica.ino
void voederbakLogica();
void herstelSchema();
void koppelVoedingAanSchema();
void voerOpdracht(uint32_t moment, const char* id);
uint32_t volgendMoment(uint32_t na);
uint32_t huidigMoment();
Reden controleerSchema(const Instellingen& nieuw);
void meldKlepResultaat(int i, bool gelukt);
void naarJuisteStand(int i);

// openen.ino, dicht.ino
void startMotorOpen(int i);
void startMotorDicht(int i);
void startOpenen(int i, Bron bron, const char* opdracht);
void verwerkOpenen(int i);
void startSluiten(int i, Bron bron, const char* opdracht);
void verwerkSluiten(int i);

// motors.ino
void allRelaysOff();
void setupMotors();
void uitzettenMotor1DichtDraaien();
void uitzettenMotor1OpenDraaien();
void uitzettenMotor2DichtDraaien();
void UitzettenMotor2OpenDraaien();
void aanzettenMotor1DichtDraaien();
void aanzettenMotor1OpenDraaien();
void aanzettenMotor2DichtDraaien();
void aanzettenMotor2OpenDraaien();

// beweging.ino
bool magStarten(int i, KlepStatus bezig, KlepStatus klaar, Bron bron, const char* opdracht);
void beginPoging(int i, KlepStatus bezig, int poging, unsigned long pauze);
bool motorDraait(int i);
bool stopMotor(int i);
void controleerNoodstop();
bool noodstopActief();
void leesKlepBijStart(int i);

// sensor.ino
void setupSensors();
bool motorOpen(int i);
bool noodstopIngedrukt();

// tijd.ino
void setupTime();
void printCurrentTime();
uint32_t nuTijd();
uint32_t secondenAan();
uint32_t maakTijd(long dag, int minuten);
long dagVan(uint32_t tijd);

// wifi.ino, mqtt.ino
void connectWifi();
void checkWifi();
int wifiSignaal();
const char* voederbakId();
void startNetwerk();
void verwerkNetwerk();
void publiceer(const char* onderwerp, const char* tekst, bool bewaren);

// berichten.ino
void brokerVerbonden();
void brokerVerbroken();
void verwerkBericht(const char* onderwerp, const char* tekst, size_t lengte, bool bewaard);
void stuurStatus();
void stuurStatusAlsNodig();
void stuurGebeurtenis(const Gebeurtenis& g);

// gebeurtenissen.ino
void meld(Soort soort, Bron bron, int klep, const char* opdracht, int poging, Reden reden, uint32_t revisie);
void bevestig(const char* logboek, uint32_t seq);
void herhaalGebeurtenissen();
void herhaalAlsNodig();
uint32_t oudsteSeq();

// opslag.ino
void laadOpslag();
void bewaarToestand();
void bewaarInstellingen();
void bewaarGebeurtenis(const Gebeurtenis& g);
void bewaarBevestigd();
void bewaarHerstart(const char* id);
Reden leesHerstart(char* id);
