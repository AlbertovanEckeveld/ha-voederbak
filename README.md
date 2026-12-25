# Voederbak voor Home Assistant

Eigen integratie voor de automatische hooivoederbak (ESP32-C3), via MQTT.

| Onderdeel | Status |
|---|---|
| [Protocol v1](protocol/v1/README.md) | concept |
| Simulator (`simulator/`) | werkt |
| Integratie `custom_components/voederbak` | discovery, verbindingsstatus, kleppen, instellingen, geschiedenis, meldingen en knoppen werken |

## Integratie

Vereist Home Assistant 2026.10 of nieuwer, met de MQTT-integratie ingesteld.

1. Kopieer `custom_components/voederbak` naar `custom_components/` in de configuratiemap van Home Assistant en herstart.
2. Verbind de voederbak of de simulator met dezelfde broker. Hij verschijnt vanzelf bij **Instellingen > Apparaten & diensten**.

Elke klep is een `cover` met openen, sluiten en stoppen. Het attribuut `position_source` zegt of de stand is gemeten (`confirmed`) of aangenomen (`assumed`), en `fault` welke storing er is. Een klep die halverwege stilstaat, telt als open.

| Instelling | Entiteit | Werking |
|---|---|---|
| Voerschema | `switch` | uit stopt het schema en sluit open kleppen; handmatig openen blijft werken |
| Voerduur | `number` | 1 tot 60 minuten, geldt voor alle voermomenten |
| Voermomenten | `text` | 1 tot 24 lokale tijden, bijvoorbeeld `07:00, 16:30` |

HA toont steeds wat de voederbak echt gebruikt. Weigert hij een wijziging, dan blijft de oude instelling actief en zie je de reden.

De geschiedenis staat in de `event`-entiteit **Activiteit**. Ook wat er gebeurde terwijl HA uitstond, komt alsnog binnen (minstens de laatste 64 gebeurtenissen). De tijdlijn toont het moment van ontvangst; het attribuut `happened_at` is het echte moment. Drie sensoren tonen de volgende voerbeurt, de laatste voerbeurt en het resultaat daarvan.

### Wie start een voerbeurt?

- **Met verbinding:** HA geeft bij elk voermoment de opdracht. Komt die niet binnen 30 seconden, bijvoorbeeld omdat HA herstart, dan begint de voederbak zelf.
- **Zonder verbinding:** de voederbak begint op tijd, volgens de laatste instellingen uit HA.

Bij **Activiteit** staat als aanleiding `command` (HA) of `schedule` (de voederbak zelf). De sensoren **Eerste keer open/dicht zonder verbinding** tonen wanneer dat gebeurde tijdens de laatste uitval waarin de kleppen bewogen.

### Meldingen

Problemen verschijnen altijd als melding in HA. Kies bij de integratie onder **Configureren** welke telefoons ook een bericht krijgen. Je krijgt een melding bij:

- een storing aan een klep, de noodstop of een klok die niet gelijkstaat;
- een voerbeurt die is gemist of na 5 minuten nog niet is gestart;
- verbinding langer dan 1 minuut kwijt, en bij herstel wanneer hij voor het eerst open en dicht ging;
- een onverwachte herstart van de voederbak.

### Knoppen

**Herstarten** werkt alleen als de motoren stilstaan. **Storing opheffen** staat standaard uit, omdat de kleppen daarna direct kunnen bewegen. Zet hem pas aan als je weet dat er niemand bij de kleppen staat wanneer je hem gebruikt.

## Simulator

Gedraagt zich als een echte voederbak volgens protocol v1, zonder hardware. Je hebt een MQTT-broker nodig.

```sh
read -rs VOEDERBAK_MQTT_PASSWORD && export VOEDERBAK_MQTT_PASSWORD
uv run python -m simulator --host <broker> --username 0251a0000001
```

Met `--ca-file ca.crt` gebruikt hij TLS op poort 8883. Typ `help` voor de opdrachten, zoals `jam 1` (klep zit vast), `press` (noodstop), `offline` en `power off`.

Instellingen, storingen en events blijven bewaard in `.simulator.json`, net als in het flash van de ESP32. Verwijder dat bestand voor een schone start. De kleppen zelf staan na het starten van de simulator altijd dicht.

## Testen

```sh
uv run pytest                    # alles; start Mosquitto in Docker
uv run pytest -m "not broker"    # snel, zonder Docker
```
