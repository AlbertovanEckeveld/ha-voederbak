/*
 * AlbertoVE Automatische Voederbak V2.0
 * Date: 20-07-2026
 * 
 * PCB ontwikkeld door Chris Jansen
 * Geprogrammeerd door Alberto van Eckeveld
 * 
 * Note: 
 * 
 * Het zijn automatische hooi voederbak voor paarden, 
 * in totaal 2 hooibakken met een klep en daaraan een motor, 
 * die de klep omhoog een naar beneden kan doen.
 * 
 * De motoren die gebruikt zijn, komen van een automatisch rolgordijn, met daaraan een touw door een catrool bevestigd aan de klep.
 * 
 * Iedere klep heeft ook een open sensor, die meet of de klep al op zijn bovenste punt is beland.
 * De dicht sensor ontbreekt in het eindresultaat, maar is wel meegenomen in het PCB design.
 * 
 * Vanaf V2.0 werkt de voederbak samen met Home Assistant, volgens protocol/v1 in deze repo.
 * Het schema en de voerduur komen uit Home Assistant. Zonder verbinding voert de voederbak zelf door.
 */

#include "voederbak.h"

const bool DEBUG = false;

const int MOTOR1_1 = 3;                                       // GPIO 3 = MOTOR 1 = relay 1 | Dicht laten draaien
const int MOTOR1_2 = 2;                                       // GPIO 2 = MOTOR 1 = relay 2 | Open laten draaien
const int MOTOR2_1 = 1;                                       // GPIO 1 = MOTOR 2 = relay 1 | Dicht laten draaien
const int MOTOR2_2 = 21;                                      // GPIO 21 = MOTOR 2 = relay 2 | Open laten draaien

const int relays[] = {
  MOTOR2_2,
  MOTOR2_1,
  MOTOR1_2,
  MOTOR1_1
};

const int SENSOR_MOTOR1_DICHT = 4;                            // GPIO 4 = SENSOR voor motor 1 of klep dicht is (wordt niet gebruikt)
const int SENSOR_MOTOR1_OPEN = 5;                             // GPIO 5 = SENSOR voor motor 1 of klep open is (
const int SENSOR_MOTOR2_DICHT = 6;                            // GPIO 6 = SENSOR voor motor 2 of klep dicht is (wordt niet gebruikt)
const int SENSOR_MOTOR2_OPEN = 7;                             // GPIO 7 = SENSOR voor motor 2 of klep open is

const int sensors[] = {
  SENSOR_MOTOR1_DICHT,
  SENSOR_MOTOR1_OPEN,
  SENSOR_MOTOR2_DICHT,
  SENSOR_MOTOR2_OPEN
};

const int MAX_OPEN_POGINGEN  = 3;                             // aantal pogingen na openen timeout per motor
//const int MAX_SLUIT_POGINGEN = 3;                           // aantal pogingen na dicht timeout per motor (wordt niet gebruikt)

const unsigned long MOTOR1_SLUITTIJD = 19000;                 // 19 seconden | Motor 1 doet 19 seconden over klep dichten
const unsigned long MOTOR2_SLUITTIJD = 27000;                 // 27 seconden | Motor 1 doet 27 seconden over klep dichten
const unsigned long MOTOR1_OPEN_TIMEOUT = 20000;              // 20 seconden | als draai timeout
const unsigned long MOTOR2_OPEN_TIMEOUT = 30000;              // 30 seconden | als draai timeout

const int NOODSTOP = 10;                                      // GPIO 10 = noodstop
const int NOODSTOP_INGEDRUKT = LOW;                           // LOW = maakcontact naar GND. Bij een verbreekcontact (veiliger bij draadbreuk): HIGH

// GPIO 21 is ook de seriele TX-pin. Zit daar een relay op, dan mag Serial hem nooit aansturen.
const bool SERIAL_VRIJ = ARDUINO_USB_CDC_ON_BOOT || (MOTOR1_1 != 21 && MOTOR1_2 != 21 && MOTOR2_1 != 21 && MOTOR2_2 != 21);

const unsigned long OMKEER_PAUZE = 500;                       // zo lang staat de motor stil voordat hij de andere kant op draait

const unsigned long SLUITTIJD[] = {MOTOR1_SLUITTIJD, MOTOR2_SLUITTIJD};
const unsigned long OPEN_TIMEOUT[] = {MOTOR1_OPEN_TIMEOUT, MOTOR2_OPEN_TIMEOUT};

MotorStatus motors[2];                                        // motor 1 en motor 2

Instellingen instellingen = {                                 // schema tot Home Assistant een ander schema stuurt
  0, true, 15, 8,
  {1 * 60, 4 * 60, 7 * 60, 10 * 60, 13 * 60, 16 * 60, 19 * 60, 22 * 60}
};

Toestand toestand;                                            // wat een herstart moet overleven
bool ingedrukt = false;                                       // is de noodstop nu ingedrukt
bool verbonden = false;                                       // is er verbinding met de MQTT broker
unsigned long herstartOp = 0;                                 // wanneer de voederbak herstart na een opdracht, 0 = niet

// Geschiedenis, zie gebeurtenissen.ino
const int MAX_GEBEURTENISSEN = 64;                            // zoveel onbevestigde gebeurtenissen blijven bewaard
Gebeurtenis gebeurtenissen[MAX_GEBEURTENISSEN];
char gebeurtenisOpdracht[MAX_GEBEURTENISSEN][ID_LENGTE];      // alleen in het geheugen, niet na stroomuitval
uint32_t laatsteSeq = 0;
uint32_t bevestigdSeq = 0;                                    // tot hier heeft Home Assistant alles verwerkt
char logboekId[9] = "";
bool herhaalNaBevestiging = false;                            // eerste bevestiging na het verbinden
unsigned long laatsteHerhaling = 0;

void setup() {                                                // stukje opstart code
  setupMotors();                                              // eerst alle relays uit, voor al het andere

  if (SERIAL_VRIJ) {
    Serial.begin(115200);
    delay(200);
  }
  Serial.println("AlbertoVE Automatische voederbak gestart");

  setupSensors();                                             // zet alle sensor GPIO's op input
  laadOpslag();                                               // haal instellingen, stand en geschiedenis op
  controleerNoodstop();
  startNetwerk();                                             // WiFi, tijd en MQTT, op de achtergrond
  enableLoopWDT();                                            // herstart de voederbak als de loop vastloopt

  Serial.println("Start-up voltooid.");
}

void loop() {                                                 // loop van de programma

  if (herstartOp) {                                           // er is een herstart gevraagd, de motoren staan stil
    if ((long)(millis() - herstartOp) >= 0) {
      ESP.restart();
    }
    delay(100);
    return;
  }

  verwerkNetwerk();                                           // berichten uit Home Assistant

  voederbakLogica();                                          // voer de voederbak logica uit

  bewaarToestand();
  stuurStatusAlsNodig();
  herhaalAlsNodig();

  if (DEBUG) {
    printCurrentTime();
    Serial.printf("open sensors: %d %d\n", motorOpen(0), motorOpen(1));
  }

  delay(100);                                                 // halt de CPU voor 100 miliseconden.
}
