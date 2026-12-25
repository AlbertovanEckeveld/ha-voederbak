"""Run the simulated feeder against an MQTT broker."""

import argparse
from collections.abc import Callable
import contextlib
import ipaddress
import os
from pathlib import Path
import queue
import sys
import threading
import time

import paho.mqtt.client as mqtt

from .device import Device
from .hardware import Flash, Hardware

KEEPALIVE = 5
TICK = 0.1
RESTART_TIME = 3
SUBSCRIPTIONS = ("config/set", "command", "event/ack")
HELP = """\
  status              toon de kleppen
  jam N | unjam N     klep N zit vast / weer los
  break N | repair N  open-sensor van klep N stuk / weer goed
  press | release     noodstop indrukken / loslaten
  offline | online    netwerk weg / terug (de voederbak draait door)
  power off|on        stroom eraf / erop
  quit                stoppen"""


class Simulator:
    """Connect the device logic to MQTT, real time and the console."""

    def __init__(self, args: argparse.Namespace) -> None:
        """Prepare the hardware and start the feeder."""
        self.args = args
        self.base = f"voederbak/{args.id}"
        self.hardware = Hardware()
        for flap in self.hardware.flaps.values():
            flap.closed_sensor = args.closed_sensors
        self.flash = Flash(args.state_file)
        self.inbox: queue.Queue[Callable[[], None]] = queue.Queue()
        self.client: mqtt.Client | None = None
        self.device: Device | None = None
        self.network = True
        self.failure_shown = False
        self.restart_at: float | None = None
        self.running = True
        self.boot("power_on")

    def boot(self, reason: str) -> None:
        """Start the feeder."""
        self.restart_at = None
        self.device = Device(
            self.args.id, self.hardware, self.flash, self.publish, time.time(), reason
        )
        print(f"Voederbak {self.args.id} gestart ({reason})")
        if self.network:
            self.connect()

    def connect(self) -> None:
        """Connect to the broker in the background."""
        client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"voederbak-{self.args.id}",
            clean_session=True,
        )
        if self.args.username:
            client.username_pw_set(
                self.args.username, os.environ.get("VOEDERBAK_MQTT_PASSWORD")
            )
        if self.args.ca_file:
            client.tls_set(ca_certs=str(self.args.ca_file))
        client.will_set(f"{self.base}/availability", "offline", qos=1, retain=True)
        client.reconnect_delay_set(1, 10)

        def on_connect(_client, _userdata, _flags, reason_code, _properties) -> None:
            self.inbox.put(lambda: self.connected(client, reason_code))

        def on_disconnect(
            _client, _userdata, _flags, _reason_code, _properties
        ) -> None:
            self.inbox.put(lambda: self.disconnected(client))

        def on_message(_client, _userdata, message) -> None:
            self.inbox.put(lambda: self.received(client, message))

        def on_connect_fail(_client, _userdata) -> None:
            self.inbox.put(lambda: self.connect_failed(client))

        client.on_connect = on_connect
        client.on_connect_fail = on_connect_fail
        client.on_disconnect = on_disconnect
        client.on_message = on_message
        client.connect_async(self.args.host, self.args.port, keepalive=KEEPALIVE)
        client.loop_start()
        self.client = client

    def connected(self, client: mqtt.Client, reason_code: mqtt.ReasonCode) -> None:
        """Subscribe and announce the feeder."""
        if client is not self.client or self.device is None:
            return
        if reason_code.is_failure:
            print(f"Broker weigert de verbinding: {reason_code}")
            return
        print("Verbonden met de broker")
        self.failure_shown = False
        client.subscribe([(f"{self.base}/{topic}", 1) for topic in SUBSCRIPTIONS])
        self.device.on_connect()

    def connect_failed(self, client: mqtt.Client) -> None:
        """Report an unreachable broker once until the next connection."""
        if client is self.client and not self.failure_shown:
            self.failure_shown = True
            print(
                f"Geen verbinding met {self.args.host}:{self.args.port}, "
                "de voederbak blijft het proberen"
            )

    def disconnected(self, client: mqtt.Client) -> None:
        """Handle a lost connection."""
        if client is self.client and self.device:
            print("Verbinding met de broker verbroken")
            self.device.on_disconnect()

    def received(self, client: mqtt.Client, message: mqtt.MQTTMessage) -> None:
        """Pass a message to the feeder."""
        if client is not self.client or self.device is None:
            return
        topic = message.topic.removeprefix(f"{self.base}/")
        if self.args.verbose or topic != "event/ack":
            print(f"<- {topic} {message.payload.decode(errors='replace')}")
        self.device.handle_message(topic, message.payload, retained=message.retain)

    def publish(self, topic: str, payload: str, retain: bool) -> None:
        """Publish a message of the feeder."""
        if self.client is None:
            return
        self.client.publish(f"{self.base}/{topic}", payload, qos=1, retain=retain)
        if self.args.verbose or topic not in ("state", "info", "config/state"):
            print(f"-> {topic} {payload}")

    def drop_connection(self) -> None:
        """Go silent without a goodbye, so the broker sends the last will."""
        client, self.client = self.client, None
        if client:
            client.loop_stop()
        if self.device:
            self.device.on_disconnect()

    def restart(self) -> None:
        """Restart as requested by a command."""
        client, self.client = self.client, None
        if client:
            for _ in range(20):
                if not client.want_write():
                    break
                time.sleep(0.05)
            client.disconnect()
            client.loop_stop()
        self.hardware.motors_off()
        self.device = None
        self.restart_at = time.time() + RESTART_TIME
        print("Voederbak herstart")

    def power_off(self) -> None:
        """Cut the power."""
        self.drop_connection()
        self.hardware.motors_off()
        self.device = None
        self.restart_at = None

    def status(self) -> None:
        """Print the flaps."""
        if self.device is None:
            print("Voederbak staat uit")
        for flap_id, flap in self.hardware.flaps.items():
            control = self.device.flaps[flap_id] if self.device else None
            print(
                f"Klep {flap_id}: {flap.position:.0%} open, motor {flap.motor or 'uit'}"
                + (
                    f", status {control.state} ({control.source}), "
                    f"storing {control.fault or 'geen'}"
                    if control
                    else ""
                )
            )

    def command(self, line: str) -> None:
        """Run a console command."""
        match line.split():
            case []:
                pass
            case ["status"]:
                self.status()
            case ["jam" | "unjam" as action, "1" | "2" as flap_id]:
                self.hardware.flaps[int(flap_id)].jammed = action == "jam"
            case ["break" | "repair" as action, "1" | "2" as flap_id]:
                flap = self.hardware.flaps[int(flap_id)]
                flap.open_sensor_broken = action == "break"
            case ["press"]:
                self.hardware.emergency_stop_pressed = True
            case ["release"]:
                self.hardware.emergency_stop_pressed = False
            case ["offline"] if self.network:
                self.network = False
                self.drop_connection()
            case ["online"] if not self.network:
                self.network = True
                if self.device:
                    self.connect()
            case ["power", "off"] if self.device:
                self.power_off()
            case ["power", "on"] if self.device is None:
                self.boot("power_on")
            case ["quit"]:
                self.running = False
            case _:
                print(HELP)

    def run(self) -> None:
        """Run until the user quits."""
        try:
            while self.running:
                with contextlib.suppress(queue.Empty):
                    while True:
                        self.inbox.get_nowait()()
                if self.device and self.device.restart_requested:
                    self.restart()
                if self.device:
                    self.device.tick(time.time(), clock_synced=True)
                elif self.restart_at and time.time() >= self.restart_at:
                    self.boot("command")
                time.sleep(TICK)
        finally:
            self.drop_connection()


def _is_local(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m simulator", description="Gesimuleerde voederbak (protocol v1)"
    )
    parser.add_argument("--host", default="localhost")
    parser.add_argument("--port", type=int, help="standaard 1883, of 8883 met TLS")
    parser.add_argument(
        "--username", help="wachtwoord via omgevingsvariabele VOEDERBAK_MQTT_PASSWORD"
    )
    parser.add_argument("--ca-file", type=Path, help="CA-certificaat; zet TLS aan")
    parser.add_argument("--id", default="0251a0000001", help="MAC-adres in kleine hex")
    parser.add_argument("--state-file", type=Path, default=Path(".simulator.json"))
    parser.add_argument("--closed-sensors", action="store_true")
    parser.add_argument("--verbose", action="store_true", help="toon alle berichten")
    args = parser.parse_args()
    if len(args.id) != 12 or set(args.id) - set("0123456789abcdef"):
        parser.error("--id moet uit 12 kleine hextekens bestaan")
    args.port = args.port or (8883 if args.ca_file else 1883)
    if not args.ca_file and not _is_local(args.host):
        print("Let op: geen TLS, het wachtwoord gaat onversleuteld over het netwerk")
    return args


def main() -> None:
    """Start the simulator."""
    simulator = Simulator(_parse_args())

    def read_console() -> None:
        for line in sys.stdin:
            simulator.inbox.put(lambda line=line: simulator.command(line))

    threading.Thread(target=read_console, daemon=True).start()
    print(HELP)
    with contextlib.suppress(KeyboardInterrupt):
        simulator.run()


if __name__ == "__main__":
    main()
