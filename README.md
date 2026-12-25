# Voederbak voor Home Assistant

Eigen integratie voor de automatische hooivoederbak (ESP32-C3), via MQTT.

| Onderdeel | Status |
|---|---|
| [Protocol v1](protocol/v1/README.md) | concept |
| Simulator (`simulator/`) | werkt |
| Integratie `custom_components/voederbak` | nog niet begonnen |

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
