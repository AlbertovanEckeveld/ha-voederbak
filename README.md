# Voederbak voor Home Assistant

Eigen integratie voor de automatische hooivoederbak (ESP32-C3), via MQTT.

| Onderdeel | Status |
|---|---|
| [Protocol v1](protocol/v1/README.md) | concept |
| Simulator (`simulator/`) | werkt |
| Integratie `custom_components/voederbak` | discovery, verbindingsstatus, kleppen, instellingen en geschiedenis werken; knoppen volgen |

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
