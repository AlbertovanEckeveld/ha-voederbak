# Voederbak-protocol v1 (concept)

Afspraken tussen de voederbak (ESP32) en Home Assistant (HA) over MQTT.
De berichten staan als JSON Schema in [schemas/](schemas/), met voorbeelden in [examples/](examples/).

## Uitgangspunten

- **HA stuurt, de voederbak vangt op.** Zolang HA bereikbaar is, start HA elke voerbeurt. Lukt dat niet, dan voert de voederbak zelf volgens de laatst ontvangen instellingen.
- **De voederbak bewaakt.** Maximale looptijd, noodstop, vergrendeling en het sluiten na de voerduur werken altijd zonder HA. HA kan ze niet omzeilen.
- **Gemeten is iets anders dan aangenomen.** Alleen een eindsensor levert `confirmed` op. Zonder dicht-sensor is een gesloten klep `assumed`.
- **Eén HA per voederbak.** Meerdere HA-installaties die dezelfde bak aansturen worden niet ondersteund.

## Algemeen

- Topics beginnen met `voederbak/<id>/`. `<id>` is het MAC-adres: 12 kleine hextekens, zonder dubbele punten.
- Berichten zijn UTF-8 JSON van maximaal 2048 bytes. Alleen `availability` is platte tekst.
- Tijdstippen zijn gehele Unix-seconden in UTC. Schematijden zijn lokale tijd (`Europe/Amsterdam`).
- De ontvanger negeert onbekende velden. Een onbekende waarde in een bekend veld geldt als onbekend en is geen reden om te crashen.
- Nieuwe optionele velden mogen binnen v1. Bij een brekende wijziging gaat `protocol` in `info` omhoog. HA weigert een versie die het niet kent.
- De voederbak verbindt met een schone sessie en een keepalive van 5 seconden.

## Topics

| Topic | Richting | QoS | Retained | Schema |
|---|---|---|---|---|
| `info` | ESP → HA | 1 | ja | `info` |
| `availability` | ESP → HA | 1 | ja | `online` of `offline` |
| `state` | ESP → HA | 1 | ja | `state` |
| `config/set` | HA → ESP | 1 | ja | `config_set` |
| `config/state` | ESP → HA | 1 | ja | `config_state` |
| `command` | HA → ESP | 1 | **nee** | `command` |
| `command/result` | ESP → HA | 1 | nee | `command_result` |
| `event` | ESP → HA | 1 | nee | `event` |
| `event/ack` | HA → ESP | 1 | nee | `event_ack` |

## Verbinden en discovery

1. De voederbak verbindt met `offline` als Last Will op `availability` (retained).
2. Hij abonneert zich op `config/set`, `command` en `event/ack`.
3. Hij publiceert `info`, `config/state`, `state` en als laatste `online`.
4. HA ontdekt de voederbak via `voederbak/+/info`. Een leeg bericht op `info` betekent dat de bak is verwijderd.

Valt de verbinding weg, dan meldt de broker dat na ongeveer 7,5 seconden (1,5 × keepalive).

## Status

De voederbak publiceert `state` bij elke wijziging en verder elke 60 seconden.

| `flaps[].state` | Betekenis |
|---|---|
| `opening`, `closing` | motor draait |
| `open`, `closed` | eindpositie; `position_source` zegt hoe zeker |
| `stopped` | gestopt tussen de eindposities |
| `unknown` | positie onbekend, bijvoorbeeld na stroomuitval tijdens beweging |

`position_source` is `confirmed` (sensor), `assumed` (looptijd) of `none`.

Een storing hoort bij één klep. De andere klep blijft gewoon werken.

| `flaps[].fault` | Betekenis |
|---|---|
| `null` | geen storing |
| `open_timeout` | open-sensor niet bereikt na alle pogingen |
| `close_timeout` | dicht-sensor niet bereikt na alle pogingen; zonder dicht-sensor: de open-sensor is na het sluiten nog actief |
| `sensor_conflict` | open- en dicht-sensor tegelijk actief |

Een klep met een storing beweegt niet meer tot `reset_fault` of een stroomonderbreking.

**Noodstop:** zolang die actief is, zijn alle relais uit en wordt elke beweging geweigerd. Na het loslaten blijft `emergency_stop` op `latched` staan tot `reset_fault` of een stroomonderbreking. Een reboot op afstand of door de watchdog heft storingen en de noodstop niet op.

## Instellingen

`config/set` bevat altijd de **volledige** configuratie.

- `revision` loopt op. HA leest eerst `config/state` en stuurt `revision + 1`.
- Hoger dan de huidige revisie: controleren, in flash opslaan, toepassen en `config/state` publiceren.
- Gelijk: negeren. Lager: weigeren met `stale_revision`.
- Een ongeldige configuratie wordt in zijn geheel geweigerd. De oude blijft actief en de reden staat in `last_rejected`.

HA toont de waarden uit `config/state`, dus wat de voederbak echt gebruikt.

Regels die de voederbak zelf controleert, naast het JSON Schema:

- Voermomenten zijn uniek en oplopend gesorteerd (anders `invalid_schedule`).
- Tussen het einde van een voerbeurt en het begin van de volgende zit minstens 5 minuten, ook over middernacht heen (anders `overlap`).

De voederbak meldt dezelfde weigering maar één keer als event, ook als `config/set` na elke verbinding opnieuw binnenkomt.

Gedrag:

- Bij een wijziging tijdens een voerbeurt beoordeelt de voederbak direct opnieuw of de kleppen open moeten zijn.
- `enabled: false` stopt het schema en sluit open kleppen. Handmatige opdrachten blijven werken.
- Wintertijd → zomertijd: een moment tussen 02:00 en 03:00 start om 03:00. Zomertijd → wintertijd: het draait één keer, de eerste keer dat die tijd voorkomt.

Motorlooptijden zijn in v1 niet instelbaar via HA, omdat een verkeerde waarde de motor of kabel kan beschadigen.

## Opdrachten

| `action` | `flap` | Werking |
|---|---|---|
| `feed` | `null` | het voermoment `feeding` (Unix-seconden) uit het schema starten |
| `open` | 1, 2 of `null` (alle) | openen; sluit vanzelf na `duration_min`, of anders na de ingestelde voerduur |
| `close` | 1, 2 of `null` | sluiten; blijft dicht tot het volgende voermoment |
| `stop` | 1, 2 of `null` | motor direct uit |
| `reset_fault` | 1, 2 of `null` | storing opheffen; `null` heft ook een losgelaten noodstop op |
| `reboot` | `null` | herstarten, alleen als alle motoren stilstaan |

Gedrag:

- Een klep die al in de gevraagde positie staat, beweegt niet en meldt meteen de uitkomst.
- Een nieuwe opdracht voor een bewegende klep vervangt de vorige. Alleen de nieuwste krijgt een uitkomst.
- Na het uitschakelen staat een motor minstens 0,5 seconde stil voordat hij weer start, ook na `stop`.
- Na `stop` blijft de klep staan tot de voerduur om is, een nieuwe opdracht of het volgende voermoment.
- Na `reset_fault` **beweegt de klep direct** naar de positie die hij op dat moment hoort te hebben.

Voerbeurten starten:

- HA stuurt `feed` op het tijdstip `next_feeding` uit `state`, met dat tijdstip als `feeding`. Komt de opdracht iets te vroeg, dan wacht de voederbak tot het voermoment.
- Is de voederbak verbonden, maar is er 30 seconden na het voermoment nog geen `feed`, dan begint hij zelf. Zonder verbinding met de broker begint hij meteen op tijd.
- Het event `opening` heeft `source: command` als HA de voerbeurt startte en `source: schedule` als de voederbak dat zelf deed.
- Is de voerbeurt al begonnen, dan antwoordt de voederbak `accepted` en verandert er niets.
- De eindtijd hangt af van het voermoment, niet van wanneer de opdracht aankwam.

Verloop:

1. HA stuurt een opdracht met een uniek `id` en een verlooptijd van maximaal 30 seconden.
2. De voederbak antwoordt op `command/result` met `accepted` of `rejected`. Krijgt HA binnen 5 seconden niets, dan is de opdracht mislukt. HA stuurt hem niet automatisch opnieuw.
3. De uitkomst volgt als `event` met hetzelfde `command_id`.

Bij `reboot` is die uitkomst het event `boot` met reden `command`. De voederbak bewaart het `command_id` daarvoor in flash en publiceert zelf `offline` voordat hij herstart.

De voederbak controleert in deze volgorde:

| Controle | Reden bij weigering |
|---|---|
| Bericht is retained | geen antwoord, alleen negeren |
| Bericht is ongeldig | `invalid` (alleen als `id` leesbaar is) |
| `id` is een van de laatste 16 | het eerdere antwoord opnieuw, niet nogmaals uitvoeren |
| Klok niet gelijkgezet | `no_time` |
| Verlopen, of meer dan 30 seconden vooruit | `expired` |
| Noodstop actief of vergrendeld | `emergency_stop` |
| Klep heeft een storing | `fault` |
| `feeding` is geen lopend of eerstvolgend voermoment (binnen 30 seconden) | `unknown_feeding` |
| Motor draait bij een `reboot` | `busy` |

`stop` wordt altijd uitgevoerd als het bericht geldig is, ook zonder klok of na de verlooptijd. `reset_fault` mag bij een storing en bij een vergrendelde noodstop, maar niet zolang de noodstop is ingedrukt. `reboot` mag bij een storing en bij de noodstop.

Bij `flap: null` met een storing op één klep voert de voederbak `open` en `close` uit op de andere. Pas als alle kleppen een storing hebben, volgt `fault`.

## Events en geschiedenis

HA verbindt met een schone MQTT-sessie. Events die binnenkomen terwijl HA uit staat zijn daardoor weg, ook met QoS 1. Daarom bevestigt HA ze zelf:

1. Elk event krijgt een oplopend `seq`, bewaard in flash. `log_id` identificeert het logboek en verandert alleen als het flash is gewist.
2. De voederbak bewaart minstens de laatste 64 onbevestigde events.
3. HA slaat een event op en stuurt daarna `event/ack` met het hoogste `seq` dat het zonder gaten heeft verwerkt.
4. Bij elke start, en als `availability` op `online` komt, stuurt HA de laatst bekende `event/ack`. De voederbak stuurt dan alles met een hoger `seq` opnieuw, van oud naar nieuw.
5. De voederbak stuurt alle onbevestigde events opnieuw na de eerste `event/ack` sinds het verbinden, na een `event/ack` die niet hoger is dan de vorige, en elke 60 seconden zolang er onbevestigde events zijn. Dat vangt verloren bevestigingen op.
6. Kent HA het `log_id` nog niet, dan stuurt het `seq: 0` met het `log_id` uit `state`.
7. HA stuurt de eerste `event/ack` pas als het abonnement op `event` actief is. Anders gaat het antwoord verloren.

HA negeert een `seq` dat het al heeft. Is de buffer vol, dan vervalt het oudste event. `oldest_seq` in `state` laat zien vanaf waar events beschikbaar zijn, zodat HA een blijvend gat herkent en eroverheen stapt. Zonder onbevestigde events is `oldest_seq` gelijk aan `last_seq + 1`.

`ts` is het moment waarop iets gebeurde, of `null` als de klok niet gelijk stond. HA zet dit tijdstip als attribuut bij het event. De tijdlijn van HA zelf toont het moment van ontvangst.

| `type` | Wanneer |
|---|---|
| `opening`, `closing` | beweging gestart (ook elke nieuwe poging, zie `attempt`) |
| `open_confirmed` | open-sensor bereikt |
| `open_failed` | alle pogingen mislukt |
| `close_confirmed` | dicht-sensor bereikt |
| `close_assumed` | looptijd verstreken, geen dicht-sensor |
| `close_failed` | dicht-sensor niet bereikt na alle pogingen; zonder dicht-sensor: de open-sensor is na het sluiten nog actief |
| `stopped` | gestopt door opdracht of noodstop |
| `feeding_missed` | voermoment helemaal voorbij zonder dat het kon starten; `reason` zegt waarom |
| `emergency_stop_pressed`, `emergency_stop_released` | noodstop |
| `fault_reset` | storing opgeheven |
| `config_applied`, `config_rejected` | instellingen verwerkt |
| `boot` | gestart; `reason` is de oorzaak |

## Beveiliging

- Alleen TLS (poort 8883). De voederbak controleert het certificaat van de broker tegen een vaste CA.
- Elke voederbak heeft een eigen account, met het `<id>` als gebruikersnaam.
- Inloggegevens staan nooit in de repo of in een MQTT-bericht.
- Alle controles hierboven gebeuren op de voederbak, ook als HA ze al heeft gedaan.

ACL voor Mosquitto (`%u` is de gebruikersnaam):

```
pattern write voederbak/%u/info
pattern write voederbak/%u/availability
pattern write voederbak/%u/state
pattern write voederbak/%u/config/state
pattern write voederbak/%u/command/result
pattern write voederbak/%u/event
pattern read voederbak/%u/config/set
pattern read voederbak/%u/command
pattern read voederbak/%u/event/ack

user homeassistant
topic read voederbak/#
topic write voederbak/+/config/set
topic write voederbak/+/command
topic write voederbak/+/event/ack
```

Zodra je een ACL-bestand instelt, mag een account alleen nog wat erin staat. Voeg dus eerst regels toe voor je andere MQTT-apparaten en voor de overige topics van HA, zoals `homeassistant/#`.

## Eisen aan de firmware

- Wifi en MQTT blokkeren de motorbewaking nooit.
- Na het opstarten sluit de voederbak niet blind. Hij bewaart de laatste eindpositie in flash en sluit alleen als de klep niet aantoonbaar of aangenomen dicht was.
- Zonder geldige klok start er geen voermoment. Zodra de klok gelijkstaat, begint een lopend voermoment alsnog.
- Staat een klep na het opstarten open en is er na 60 seconden nog geen klok, dan sluit hij.
- Gemiste voermomenten worden tot 24 uur terug gemeld, maar nooit ingehaald.
- Na een reboot tijdens een voerbeurt gaat die voerbeurt verder tot de oorspronkelijke eindtijd.
