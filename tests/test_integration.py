"""Test the integration in Home Assistant, connected to the simulated feeder."""

from collections.abc import Callable, Iterator
from datetime import UTC, datetime
import json
from pathlib import Path
import time
from typing import Any
from unittest.mock import patch

from freezegun.api import FrozenDateTimeFactory
from homeassistant.components import mqtt
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.dispatcher import async_dispatcher_send
from jsonschema import Draft202012Validator
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_mqtt_message,
)

from custom_components.voederbak.const import DOMAIN
from simulator.device import Device
from simulator.hardware import Flash, Hardware

ROOT = Path(__file__).parent.parent
DEVICE_ID = "0251a0000001"
BASE = f"voederbak/{DEVICE_ID}"
FLAP_1 = "cover.voederbak_0001_flap_1"
FLAP_2 = "cover.voederbak_0001_flap_2"
COMMAND_SCHEMA = json.loads(
    (ROOT / "protocol/v1/schemas/command.schema.json").read_text()
)


class Bridge:
    """Connect the simulated feeder to the mocked broker."""

    def __init__(
        self, hass: HomeAssistant, mqtt_mock: Any, freezer: FrozenDateTimeFactory
    ) -> None:
        """Boot a feeder with closed flaps."""
        self.hass = hass
        self.commands: list[dict[str, Any]] = []
        self.silent = False
        self.retained: dict[str, str] = {}
        self.hardware = Hardware()
        self.freezer = freezer
        self.now = time.time()
        self.device = Device(DEVICE_ID, self.hardware, Flash(), self.publish, self.now)
        mqtt_mock.async_publish.side_effect = self._to_feeder

        subscribe = mqtt.async_subscribe

        async def subscribe_with_retained(
            hass: HomeAssistant, topic: str, handler: Any, **kwargs: Any
        ) -> Callable[[], None]:
            """Deliver retained messages, which the mocked broker does not."""
            unsubscribe = await subscribe(hass, topic, handler, **kwargs)
            if topic in self.retained:
                async_fire_mqtt_message(
                    hass, topic, self.retained[topic], qos=1, retain=True
                )
            return unsubscribe

        self.subscribe = subscribe_with_retained

    def publish(self, topic: str, payload: str, retain: bool = True) -> None:
        """Publish a message as the feeder."""
        if retain:
            self.retained[f"{BASE}/{topic}"] = payload
        # The broker only sets the retain flag for new subscriptions.
        async_fire_mqtt_message(self.hass, f"{BASE}/{topic}", payload, qos=1)

    async def _to_feeder(
        self, topic: str, payload: str, qos: int, retain: bool, *_: Any, **__: Any
    ) -> None:
        assert (topic, qos, retain) == (f"{BASE}/command", 1, False)
        command = json.loads(payload)
        Draft202012Validator(COMMAND_SCHEMA).validate(command)
        self.commands.append(command)
        if not self.silent:
            self.device.handle_message("command", payload.encode(), retained=False)

    async def run(self, seconds: float) -> None:
        """Let time pass."""
        end = self.now + seconds
        while self.now < end:
            self.now += 0.5
            self.device.tick(self.now, clock_synced=True)
        self.freezer.move_to(datetime.fromtimestamp(self.now, UTC))
        await self.hass.async_block_till_done()


@pytest.fixture(autouse=True)
def _custom_integrations(enable_custom_integrations: None) -> None:
    """Load the integration from this repository."""


@pytest.fixture
def expected_lingering_timers() -> bool:
    """Allow the timers of the mocked MQTT client; the integration has none."""
    return True


@pytest.fixture
def bridge(
    hass: HomeAssistant, mqtt_mock: Any, freezer: FrozenDateTimeFactory
) -> Iterator[Bridge]:
    """Return a feeder that is not connected yet, between two feedings."""
    freezer.move_to("2026-12-28 08:00:00+00:00")
    bridge = Bridge(hass, mqtt_mock, freezer)
    with patch(
        "custom_components.voederbak.feeder.mqtt.async_subscribe", bridge.subscribe
    ):
        yield bridge


@pytest.fixture
async def feeder(hass: HomeAssistant, bridge: Bridge) -> Bridge:
    """Return a connected feeder that was added to Home Assistant."""
    bridge.device.on_connect()
    await hass.async_block_till_done()
    [flow] = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], {})
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Voederbak 0001"
    assert result["result"].state is ConfigEntryState.LOADED
    await bridge.run(40)
    return bridge


async def _call(hass: HomeAssistant, service: str, entity_id: str) -> None:
    await hass.services.async_call(
        "cover", service, {"entity_id": entity_id}, blocking=True
    )


async def test_open_stop_close(hass: HomeAssistant, feeder: Bridge) -> None:
    """A flap follows commands, the other flap does not move."""
    assert hass.states.get(FLAP_1).state == "closed"
    assert hass.states.get(FLAP_1).attributes["position_source"] == "assumed"

    await _call(hass, "open_cover", FLAP_1)
    await feeder.run(1)
    assert hass.states.get(FLAP_1).state == "opening"
    await _call(hass, "stop_cover", FLAP_1)
    await feeder.run(1)
    assert hass.states.get(FLAP_1).state == "open"
    assert hass.states.get(FLAP_1).attributes["position_source"] == "none"
    await _call(hass, "open_cover", FLAP_1)
    await feeder.run(30)
    assert hass.states.get(FLAP_1).attributes["position_source"] == "confirmed"
    await _call(hass, "close_cover", FLAP_1)
    await feeder.run(1)
    assert hass.states.get(FLAP_1).state == "closing"
    assert hass.states.get(FLAP_2).state == "closed"
    assert [(c["action"], c["flap"]) for c in feeder.commands] == [
        ("open", 1),
        ("stop", 1),
        ("open", 1),
        ("close", 1),
    ]


async def test_refused_command(hass: HomeAssistant, feeder: Bridge) -> None:
    """The user sees why the feeder refuses."""
    feeder.hardware.emergency_stop_pressed = True
    await feeder.run(1)
    with pytest.raises(HomeAssistantError) as error:
        await _call(hass, "open_cover", FLAP_1)
    assert error.value.translation_key == "rejected_emergency_stop"


async def test_unknown_reason(hass: HomeAssistant, feeder: Bridge) -> None:
    """A reason of newer firmware still gives a message."""
    with (
        patch.object(feeder.device, "_refuse_reason", return_value="too_cold"),
        pytest.raises(HomeAssistantError) as error,
    ):
        await _call(hass, "open_cover", FLAP_1)
    assert error.value.translation_key == "rejected_unknown"


async def test_no_answer(hass: HomeAssistant, feeder: Bridge) -> None:
    """A lost command fails and is not repeated."""
    feeder.silent = True
    with (
        patch("custom_components.voederbak.feeder.RESULT_TIMEOUT", 0),
        pytest.raises(HomeAssistantError) as error,
    ):
        await _call(hass, "open_cover", FLAP_1)
    assert error.value.translation_key == "no_answer"
    assert len(feeder.commands) == 1


async def test_fault_on_one_flap(hass: HomeAssistant, feeder: Bridge) -> None:
    """A jammed flap reports its fault, the other keeps working."""
    feeder.hardware.flaps[1].jammed = True
    await _call(hass, "open_cover", FLAP_1)
    await feeder.run(180)
    assert hass.states.get(FLAP_1).attributes["fault"] == "open_timeout"
    assert hass.states.get(FLAP_2).attributes["fault"] is None
    with pytest.raises(HomeAssistantError) as error:
        await _call(hass, "open_cover", FLAP_1)
    assert error.value.translation_key == "rejected_fault"


async def test_unavailable(hass: HomeAssistant, feeder: Bridge) -> None:
    """The last will makes the flaps unavailable until the feeder is back."""
    async_fire_mqtt_message(hass, f"{BASE}/availability", "offline")
    await hass.async_block_till_done()
    assert hass.states.get(FLAP_1).state == "unavailable"
    async_fire_mqtt_message(hass, f"{BASE}/availability", "online")
    await hass.async_block_till_done()
    assert hass.states.get(FLAP_1).state == "closed"


@pytest.mark.parametrize("payload", ["{", "[]", '{"flaps": 1}', '{"flaps": [1]}'])
async def test_invalid_state_is_ignored(
    hass: HomeAssistant, feeder: Bridge, payload: str
) -> None:
    """A broken message does not change the last known status."""
    async_fire_mqtt_message(hass, f"{BASE}/state", payload)
    await hass.async_block_till_done()
    assert hass.states.get(FLAP_1).state == "closed"


async def test_unknown_values(hass: HomeAssistant, feeder: Bridge) -> None:
    """Values of newer firmware are unknown, and a fault stays visible."""
    flap = {"id": 1, "state": "half", "position_source": "camera", "fault": "ice"}
    async_fire_mqtt_message(hass, f"{BASE}/state", json.dumps({"flaps": [flap]}))
    await hass.async_block_till_done()
    state = hass.states.get(FLAP_1)
    assert state.state == "unknown"
    assert state.attributes["position_source"] == "none"
    assert state.attributes["fault"] == "unknown"
    assert hass.states.get(FLAP_2).state == "unavailable"


async def test_firmware_update(
    hass: HomeAssistant, feeder: Bridge, device_registry: dr.DeviceRegistry
) -> None:
    """New firmware is shown on the device without a restart."""
    info = {**feeder.device._info(), "fw_version": "9.9.9"}
    feeder.publish("info", json.dumps(info))
    await hass.async_block_till_done()
    [entry] = hass.config_entries.async_entries(DOMAIN)
    device = device_registry.async_get_device_by_identifier(
        (DOMAIN, DEVICE_ID), entry.entry_id
    )
    assert device.sw_version == "9.9.9"


def _info(**changes: Any) -> str:
    info = json.loads((ROOT / "protocol/v1/examples/valid/info.json").read_text())
    return json.dumps({**info, "id": DEVICE_ID, **changes})


@pytest.mark.parametrize(
    "payload",
    [
        "",
        "{",
        _info(id="ffffffffffff"),
        _info(protocol=2),
        _info(protocol=True),
        _info(flaps=[]),
        _info(model=None),
    ],
)
async def test_not_discovered(
    hass: HomeAssistant, bridge: Bridge, payload: str
) -> None:
    """Invalid, removed and unsupported feeders are not offered."""
    async_fire_mqtt_message(hass, f"{BASE}/info", payload)
    await hass.async_block_till_done()
    assert not hass.config_entries.flow.async_progress_by_handler(DOMAIN)


async def test_configured_feeder_is_not_offered_again(
    hass: HomeAssistant, bridge: Bridge
) -> None:
    """A known feeder does not start a second flow."""
    MockConfigEntry(domain=DOMAIN, unique_id=DEVICE_ID).add_to_hass(hass)
    async_fire_mqtt_message(hass, f"{BASE}/info", _info())
    await hass.async_block_till_done()
    assert not hass.config_entries.flow.async_progress_by_handler(DOMAIN)


async def test_add_by_hand_explains_discovery(hass: HomeAssistant) -> None:
    """Adding by hand tells that feeders are found automatically."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    assert result["reason"] == "discovery_only"


async def test_setup_retries_without_feeder(
    hass: HomeAssistant, bridge: Bridge
) -> None:
    """Setup is retried when the broker does not know the feeder."""
    entry = MockConfigEntry(domain=DOMAIN, unique_id=DEVICE_ID)
    entry.add_to_hass(hass)
    with patch("custom_components.voederbak.feeder.INFO_TIMEOUT", 0):
        await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert entry.error_reason_translation_key == "not_found"


@pytest.mark.parametrize("language", ["en", "nl"])
def test_translations_are_complete(language: str) -> None:
    """Every language has the same texts, and every refusal has one."""
    folder = ROOT / "custom_components/voederbak/translations"

    def keys(data: Any, path: str = "") -> set[str]:
        if not isinstance(data, dict):
            return {path}
        return {key for name in data for key in keys(data[name], f"{path}.{name}")}

    texts = json.loads((folder / f"{language}.json").read_text())
    assert keys(texts) == keys(json.loads((folder / "en.json").read_text()))
    schema = json.loads(
        (ROOT / "protocol/v1/schemas/command_result.schema.json").read_text()
    )
    for reason in filter(None, schema["properties"]["reason"]["enum"]):
        assert f"rejected_{reason}" in texts["exceptions"]


async def test_other_protocol_after_update(hass: HomeAssistant, feeder: Bridge) -> None:
    """Commands stop when new firmware uses an unsupported protocol."""
    feeder.publish("info", _info(protocol=2))
    await hass.async_block_till_done()
    [entry] = hass.config_entries.async_entries(DOMAIN)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert entry.error_reason_translation_key == "unsupported_protocol"


async def test_broker_connection_lost(hass: HomeAssistant, feeder: Bridge) -> None:
    """Without a broker the status is unknown, so the flaps are unavailable."""
    async_dispatcher_send(hass, "mqtt_connection_state", False)
    await hass.async_block_till_done()
    assert hass.states.get(FLAP_1).state == "unavailable"
