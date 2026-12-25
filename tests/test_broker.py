"""Run the simulator against a real Mosquitto with the documented ACL."""

import asyncio
from collections.abc import AsyncIterator, Callable, Iterator
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import queue
import shutil
import socket
import subprocess
import sys
import threading
import time

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import (
    Event,
    EventStateChangedData,
    HomeAssistant,
    callback,
)
from homeassistant.helpers.event import async_track_state_change_event
import paho.mqtt.client as mqtt
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from simulator.schedule import TIMEZONE

ROOT = Path(__file__).parent.parent
DEVICE_ID = "0251a0000001"
PASSWORD = "test-only"
FLAP = "cover.voederbak_0001_flap_1"

pytestmark = [
    pytest.mark.usefixtures("socket_enabled"),
    pytest.mark.broker,
    pytest.mark.skipif(shutil.which("docker") is None, reason="needs Docker"),
]


@pytest.fixture(scope="module")
def broker(tmp_path_factory: pytest.TempPathFactory) -> Iterator[int]:
    """Start Mosquitto on a free local port."""
    config = tmp_path_factory.mktemp("mosquitto")
    readme = (ROOT / "protocol" / "v1" / "README.md").read_text()
    acl = readme.split("```\npattern", 1)[1].split("```", 1)[0]
    (config / "acl").write_text(f"pattern{acl}")
    (config / "mosquitto.conf").write_text(
        "listener 1883\nallow_anonymous false\n"
        "password_file /tmp/passwd\nacl_file /tmp/acl\n"
    )
    script = (
        "cp /test/acl /tmp/acl && touch /tmp/passwd && chmod 600 /tmp/acl /tmp/passwd"
        f" && mosquitto_passwd -b /tmp/passwd {DEVICE_ID} {PASSWORD}"
        f" && mosquitto_passwd -b /tmp/passwd homeassistant {PASSWORD}"
        " && chown mosquitto /tmp/acl /tmp/passwd"
        " && exec mosquitto -c /test/mosquitto.conf"
    )
    container = subprocess.run(
        [
            *("docker", "run", "--rm", "-d", "-p", "127.0.0.1::1883"),
            *("-v", f"{config}:/test:ro", "eclipse-mosquitto:2", "sh", "-c", script),
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    try:
        address = subprocess.run(
            ["docker", "port", container, "1883"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        yield int(address.split(":")[-1])
    finally:
        subprocess.run(["docker", "stop", "-t", "1", container], capture_output=True)


class Client:
    """A client with the rights of Home Assistant."""

    def __init__(self, port: int, username: str = "homeassistant") -> None:
        """Connect and collect all messages."""
        self.messages: queue.Queue[tuple[str, str]] = queue.Queue()
        self.mqtt = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        self.mqtt.username_pw_set(username, PASSWORD)
        self.mqtt.on_connect = lambda client, *_: client.subscribe("voederbak/#", 1)
        subscribed = threading.Event()
        self.mqtt.on_subscribe = lambda *_: subscribed.set()
        self.mqtt.on_message = lambda _client, _userdata, message: self.messages.put(
            (message.topic.split("/", 2)[2], message.payload.decode())
        )
        deadline = time.monotonic() + 15
        while True:
            try:
                self.mqtt.connect("127.0.0.1", port)
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.2)
        self.mqtt.loop_start()
        assert subscribed.wait(10)

    def send(self, topic: str, payload: dict, retain: bool = False) -> None:
        """Publish to the feeder."""
        self.mqtt.publish(
            f"voederbak/{DEVICE_ID}/{topic}", json.dumps(payload), 1, retain
        )

    def wait(
        self, topic: str, matches: Callable[[str], bool], timeout: float = 15
    ) -> str:
        """Return the first matching message."""
        deadline = time.monotonic() + timeout
        while (left := deadline - time.monotonic()) > 0:
            try:
                name, payload = self.messages.get(timeout=left)
            except queue.Empty:
                break
            if name == topic and matches(payload):
                return payload
        pytest.fail(f"no matching message on {topic}")


@pytest.fixture
def home_assistant(socket_enabled: None, broker: int) -> Iterator[Client]:
    """Return a connected client."""
    client = Client(broker)
    yield client
    client.mqtt.disconnect()
    client.mqtt.loop_stop()


@pytest.fixture
def simulator(
    broker: int, home_assistant: Client, tmp_path: Path
) -> Iterator[Callable[[str], None]]:
    """Start the simulator and return a function for console commands."""
    process = subprocess.Popen(
        [
            *(sys.executable, "-m", "simulator", "--port", str(broker)),
            *("--username", DEVICE_ID, "--state-file", str(tmp_path / "state.json")),
        ],
        cwd=ROOT,
        env={**os.environ, "VOEDERBAK_MQTT_PASSWORD": PASSWORD},
        stdin=subprocess.PIPE,
        text=True,
    )
    assert process.stdin

    def console(line: str) -> None:
        process.stdin.write(f"{line}\n")
        process.stdin.flush()

    yield console
    console("quit")
    process.wait(10)


def _command(action: str, flap: int | None) -> dict:
    return {
        "id": f"{action}-{time.time_ns()}",
        "expires": int(time.time()) + 15,
        "action": action,
        "flap": flap,
    }


def test_settings_and_opening(
    home_assistant: Client, simulator: Callable[[str], None]
) -> None:
    """Settings are taken over and an opening is confirmed."""
    ha = home_assistant
    ha.wait("availability", lambda payload: payload == "online")
    config = {
        "revision": 1,
        "enabled": False,
        "feed_duration_min": 5,
        "schedule": ["10:00"],
    }
    ha.send("config/set", config, retain=True)
    ha.wait("config/state", lambda payload: json.loads(payload)["revision"] == 1)

    command = _command("open", 1)
    ha.send("command", command)
    ha.wait("command/result", lambda p: json.loads(p)["status"] == "accepted")
    opened = ha.wait(
        "event", lambda p: json.loads(p)["type"] == "open_confirmed", timeout=30
    )
    assert json.loads(opened)["command_id"] == command["id"]


def test_connection_loss(
    home_assistant: Client, simulator: Callable[[str], None]
) -> None:
    """The broker reports a silent feeder as offline."""
    ha = home_assistant
    ha.wait("availability", lambda payload: payload == "online")
    lost_at = time.monotonic()
    simulator("offline")
    ha.wait("availability", lambda payload: payload == "offline")
    assert time.monotonic() - lost_at < 13
    simulator("online")
    ha.wait("availability", lambda payload: payload == "online")


def test_reboot(home_assistant: Client, simulator: Callable[[str], None]) -> None:
    """A reboot is confirmed by the boot event."""
    ha = home_assistant
    ha.wait(
        "state",
        lambda p: all(f["state"] == "closed" for f in json.loads(p)["flaps"]),
        timeout=40,
    )
    command = _command("reboot", None)
    ha.send("command", command)
    ha.wait("availability", lambda payload: payload == "offline")
    state = json.loads(ha.wait("state", lambda _: True))
    ha.wait("availability", lambda payload: payload == "online")
    ha.send("event/ack", {"log_id": state["log_id"], "seq": 0})
    ha.wait("event", lambda p: json.loads(p)["command_id"] == command["id"])


def test_feeder_cannot_command_itself(broker: int, home_assistant: Client) -> None:
    """The ACL blocks a feeder from sending commands or using another id."""
    feeder = Client(broker, DEVICE_ID)
    feeder.send("command", _command("open", 1))
    feeder.mqtt.publish("voederbak/ffffffffffff/state", "forged", 1)
    feeder.mqtt.publish(f"voederbak/{DEVICE_ID}/event", "allowed", 1)
    seen = []
    while not seen or seen[-1] != ("event", "allowed"):
        seen.append(home_assistant.messages.get(timeout=5))
    assert "forged" not in [payload for _, payload in seen]
    assert "command" not in [topic for topic, _ in seen]
    feeder.mqtt.disconnect()
    feeder.mqtt.loop_stop()


def test_unreachable_broker_is_reported(tmp_path: Path) -> None:
    """The simulator tells when nothing listens on the broker port."""
    with socket.socket() as unused:
        unused.bind(("127.0.0.1", 0))
        process = subprocess.Popen(
            [
                *(sys.executable, "-u", "-m", "simulator"),
                *("--port", str(unused.getsockname()[1])),
                *("--state-file", str(tmp_path / "state.json")),
            ],
            cwd=ROOT,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        time.sleep(3)
        output, _ = process.communicate("quit\n", timeout=10)
    assert output.count("Geen verbinding met localhost") == 1


async def wait_for(condition: Callable[[], object], timeout: float) -> None:
    """Wait in real time until the condition is true."""
    async with asyncio.timeout(timeout):
        while not condition():
            await asyncio.sleep(0.1)


@pytest.fixture
async def added_feeder(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    mock_hass_config: None,
    hass_storage: dict,
    broker: int,
    simulator: Callable[[str], None],
) -> AsyncIterator[None]:
    """Add the simulator to Home Assistant through discovery."""
    entry = MockConfigEntry(
        domain="mqtt",
        version=2,
        data={
            "broker": "127.0.0.1",
            "port": broker,
            "username": "homeassistant",
            "password": PASSWORD,
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    flows = hass.config_entries.flow
    await wait_for(lambda: flows.async_progress_by_handler("voederbak"), 15)
    [flow] = flows.async_progress_by_handler("voederbak")
    result = await flows.async_configure(flow["flow_id"], {})
    feeder = result["result"]
    assert feeder.state is ConfigEntryState.LOADED
    yield
    assert await hass.config_entries.async_unload(feeder.entry_id)
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_integration(
    hass: HomeAssistant, added_feeder: None, simulator: Callable[[str], None]
) -> None:
    """Home Assistant opens a flap and sees the feeder disappear and return."""

    def flap_is(state: str) -> bool:
        entity = hass.states.get(FLAP)
        return entity is not None and entity.state == state

    await wait_for(lambda: flap_is("closed"), 40)
    await hass.services.async_call(
        "cover", "open_cover", {"entity_id": FLAP}, blocking=True
    )
    await wait_for(lambda: flap_is("opening"), 5)
    await wait_for(lambda: flap_is("open"), 30)
    assert hass.states.get(FLAP).attributes["position_source"] == "confirmed"

    duration = "number.voederbak_0001_feeding_duration"
    await hass.services.async_call(
        "number", "set_value", {"entity_id": duration, "value": 10}, blocking=True
    )
    await wait_for(lambda: hass.states.get(duration).state == "10", 5)

    def last_event() -> str:
        return hass.states.get(activity).attributes["event_type"]

    activity = "event.voederbak_0001_activity"
    await wait_for(lambda: last_event() == "config_applied", 5)

    simulator("offline")
    await wait_for(lambda: flap_is("unavailable"), 13)
    simulator("press")
    simulator("online")
    await wait_for(lambda: flap_is("open"), 10)
    await wait_for(lambda: last_event() == "emergency_stop_pressed", 5)


async def test_home_assistant_starts_feeding(
    hass: HomeAssistant, added_feeder: None
) -> None:
    """A feeding in the next minute is started by Home Assistant, on time."""
    seen: list[dict] = []

    @callback
    def collect(event: Event[EventStateChangedData]) -> None:
        if event.data["new_state"]:
            seen.append(dict(event.data["new_state"].attributes))

    async_track_state_change_event(hass, "event.voederbak_0001_activity", collect)
    times = "text.voederbak_0001_feeding_times"
    await wait_for(lambda: hass.states.get(times).state != "unavailable", 10)
    # Leave a few seconds to send the schedule.
    start = datetime.now(TIMEZONE) + timedelta(seconds=65)
    start = start.replace(second=0, microsecond=0)
    await hass.services.async_call(
        "text",
        "set_value",
        {"entity_id": times, "value": f"{start:%H:%M}"},
        blocking=True,
    )
    await wait_for(lambda: any(e["event_type"] == "opening" for e in seen), 80)
    [opening, *_] = [event for event in seen if event["event_type"] == "opening"]
    assert opening["source"] == "command"
    happened_at = datetime.fromisoformat(opening["happened_at"])
    assert 0 <= (happened_at - start).total_seconds() <= 3
