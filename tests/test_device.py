"""Test the feeder behaviour described in the protocol, with a fake clock."""

from collections.abc import Callable, Iterator
from datetime import datetime
import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
import pytest

from firmware.test.runner import FirmwareRunner
from simulator.device import Device
from simulator.hardware import Flash, Hardware
from simulator.schedule import TIMEZONE, check_schedule, feedings_between

SCHEMAS = Path(__file__).parent.parent / "protocol" / "v1" / "schemas"
SCHEDULE = ["10:00", "14:00"]


def local(text: str) -> float:
    """Return Unix seconds for a local time."""
    return datetime.fromisoformat(text).replace(tzinfo=TIMEZONE).timestamp()


class Feeder:
    """A simulated feeder that starts at 09:00 with closed flaps."""

    def __init__(self, device_type: Callable[..., Any] = Device) -> None:
        """Boot, connect and apply a simple schedule."""
        self.device_type = device_type
        self.hardware = Hardware()
        self.flash = Flash()
        self.now = local("2026-12-28 09:00")
        self.messages: list[tuple[str, Any, bool]] = []
        self.synced = True
        self.revision = 0
        self.commands = 0
        self.boot()
        self.configure()
        self.run(60)
        self.log_id = self.state["log_id"]
        self.acknowledge(self.state["last_seq"])
        self.messages.clear()

    def boot(self, reason: str = "power_on") -> None:
        """Start the feeder and connect."""
        self.device = self.device_type(
            "0251a0000001", self.hardware, self.flash, self._publish, self.now, reason
        )
        self.device.on_connect()

    def _publish(self, topic: str, payload: str, retain: bool) -> None:
        if topic == "availability":
            self.messages.append((topic, payload, retain))
            return
        data = json.loads(payload)
        schema = json.loads(
            (SCHEMAS / f"{topic.replace('/', '_')}.schema.json").read_text()
        )
        Draft202012Validator(schema).validate(data)
        assert len(payload.encode()) <= 2048
        self.messages.append((topic, data, retain))

    def run(self, seconds: float) -> None:
        """Let time pass."""
        end = self.now + seconds
        while self.now < end:
            self.now = min(end, self.now + 0.5)
            self.device.tick(self.now, clock_synced=self.synced)
            for flap in self.hardware.flaps.values():
                assert flap.motor is None or not self.hardware.emergency_stop_pressed

    def run_until(self, text: str) -> None:
        """Let time pass until a local time on the test day."""
        self.run(local(f"2026-12-28 {text}") - self.now)

    def send(self, topic: str, data: Any, *, retained: bool = False) -> None:
        """Send a message to the feeder."""
        self.device.handle_message(topic, json.dumps(data).encode(), retained=retained)

    def acknowledge(self, seq: int) -> None:
        """Acknowledge events, or ask for a resend with an old number."""
        self.send("event/ack", {"log_id": self.log_id, "seq": seq})

    def configure(self, **changes: Any) -> None:
        """Send a new configuration."""
        self.revision += 1
        config = {
            "revision": self.revision,
            "enabled": True,
            "feed_duration_min": 15,
            "schedule": SCHEDULE,
            **changes,
        }
        self.send("config/set", config, retained=True)

    def command(self, action: str, flap: int | None = None, **extra: Any) -> dict:
        """Send a command and return its result."""
        self.commands += 1
        command = {
            "id": f"command-{self.commands}",
            "expires": int(self.now) + 15,
            "action": action,
            "flap": flap,
            **extra,
        }
        self.send("command", command)
        return self.of("command/result")[-1]

    def of(self, topic: str) -> list[Any]:
        """Return the payloads published on a topic."""
        return [data for name, data, _ in self.messages if name == topic]

    def events(self, flap: int | None = None) -> list[str]:
        """Return the event types without resends, optionally of one flap."""
        unique = {event["seq"]: event for event in self.of("event")}
        return [
            event["type"]
            for _, event in sorted(unique.items())
            if flap is None or event["flap"] == flap
        ]

    @property
    def state(self) -> dict[str, Any]:
        """Return the last published state."""
        return self.of("state")[-1]

    def flap_states(self) -> list[str]:
        """Return the last published flap states."""
        return [flap["state"] for flap in self.state["flaps"]]


@pytest.fixture(params=["simulator", "firmware"])
def feeder(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Feeder]:
    """Return a feeder at 09:01, simulated or running the real firmware."""
    if request.param == "simulator":
        yield Feeder()
        return
    if request.node.get_closest_marker("closed_sensor"):
        pytest.skip("the firmware does not use closed sensors")
    program = request.getfixturevalue("firmware_program")
    with FirmwareRunner(program, tmp_path) as runner:
        yield Feeder(runner.boot)


def test_connect_order(feeder: Feeder) -> None:
    """The feeder announces itself and says online last."""
    feeder.device.on_connect()
    assert [(topic, retain) for topic, _, retain in feeder.messages] == [
        ("info", True),
        ("config/state", True),
        ("state", True),
        ("availability", True),
    ]


def test_scheduled_feeding(feeder: Feeder) -> None:
    """A feeding opens with confirmation and closes on time."""
    feeder.run_until("10:05")
    assert feeder.flap_states() == ["open", "open"]
    assert feeder.state["last_feeding"] == {
        "ts": int(local("2026-12-28 10:00")),
        "result": "confirmed",
    }
    assert feeder.state["next_feeding"] == int(local("2026-12-28 14:00"))
    feeder.run_until("10:16")
    assert feeder.events(1) == ["opening", "open_confirmed", "closing", "close_assumed"]
    assert feeder.events(2) == feeder.events(1)
    assert {event["source"] for event in feeder.of("event")} == {"schedule"}
    assert feeder.flap_states() == ["closed", "closed"]


def test_feeding_without_connection(feeder: Feeder) -> None:
    """The schedule runs offline and the history arrives afterwards."""
    feeder.device.on_disconnect()
    feeder.run_until("10:20")
    assert feeder.messages == []
    feeder.device.on_connect()
    feeder.acknowledge(0)
    assert feeder.events(1)[-4:] == [
        "opening",
        "open_confirmed",
        "closing",
        "close_assumed",
    ]
    opened = [e for e in feeder.of("event") if e["type"] == "open_confirmed"]
    assert opened[0]["ts"] < local("2026-12-28 10:01")


def test_failed_flap_does_not_block_the_other(feeder: Feeder) -> None:
    """A jammed flap stops after three attempts, the other keeps feeding."""
    feeder.hardware.flaps[1].jammed = True
    feeder.run_until("10:05")
    assert feeder.events(1) == ["opening"] * 3 + ["open_failed"]
    assert feeder.hardware.flaps[1].motor is None
    assert feeder.state["flaps"][0]["fault"] == "open_timeout"
    assert feeder.state["last_feeding"]["result"] == "partial"
    feeder.run_until("14:05")
    assert feeder.events(2) == [
        "opening",
        "open_confirmed",
        "closing",
        "close_assumed",
        "opening",
        "open_confirmed",
    ]
    assert feeder.command("open", 1)["reason"] == "fault"


def test_reset_fault_resumes_feeding(feeder: Feeder) -> None:
    """After a reset the flap moves to where it should be."""
    feeder.hardware.flaps[1].jammed = True
    feeder.run_until("10:05")
    feeder.hardware.flaps[1].jammed = False
    assert feeder.command("reset_fault", 1)["status"] == "accepted"
    feeder.run(30)
    assert feeder.flap_states() == ["open", "open"]


def test_missed_feeding_when_all_flaps_failed(feeder: Feeder) -> None:
    """A feeding that no flap can start is reported as missed."""
    for flap in feeder.hardware.flaps.values():
        flap.open_sensor_broken = True
    feeder.run_until("10:05")
    assert feeder.state["last_feeding"]["result"] == "failed"
    feeder.run_until("14:16")
    assert feeder.of("event")[-1]["reason"] == "fault"
    assert feeder.state["last_feeding"]["result"] == "missed"


def test_emergency_stop(feeder: Feeder) -> None:
    """The emergency stop latches until it is released and reset."""
    feeder.run_until("10:00")
    feeder.command("feed", feeding=int(feeder.now))
    feeder.run(5)
    feeder.hardware.emergency_stop_pressed = True
    feeder.run(2)
    assert feeder.flap_states() == ["stopped", "stopped"]
    assert feeder.command("reset_fault")["reason"] == "emergency_stop"
    feeder.hardware.emergency_stop_pressed = False
    feeder.run(2)
    assert feeder.state["emergency_stop"] == "latched"
    assert feeder.command("open")["reason"] == "emergency_stop"
    assert feeder.command("reset_fault", 1)["status"] == "accepted"
    feeder.run(2)
    assert feeder.state["emergency_stop"] == "latched"
    assert feeder.command("reset_fault")["status"] == "accepted"
    feeder.run(60)
    assert feeder.state["emergency_stop"] == "released"
    assert feeder.flap_states() == ["open", "open"]


def test_missed_feeding_by_emergency_stop(feeder: Feeder) -> None:
    """A latched emergency stop also blocks the schedule."""
    feeder.hardware.emergency_stop_pressed = True
    feeder.run(2)
    feeder.hardware.emergency_stop_pressed = False
    feeder.run_until("10:20")
    assert feeder.of("event")[-1]["type"] == "feeding_missed"
    assert feeder.of("event")[-1]["reason"] == "emergency_stop"


@pytest.mark.parametrize(
    ("reason", "expected"), [("command", "latched"), ("power_on", "released")]
)
def test_only_power_cycle_clears_emergency_stop(
    feeder: Feeder, reason: str, expected: str
) -> None:
    """A remote restart keeps the latch, cutting the power clears it."""
    feeder.hardware.emergency_stop_pressed = True
    feeder.run(2)
    feeder.hardware.emergency_stop_pressed = False
    feeder.run(2)
    feeder.boot(reason)
    assert feeder.state["emergency_stop"] == expected


def test_manual_open_closes_by_itself(feeder: Feeder) -> None:
    """A manual opening ends after its own duration."""
    result = feeder.command("open", 1, duration_min=2)
    feeder.run(60)
    assert feeder.flap_states() == ["open", "closed"]
    confirmed = feeder.of("event")[-1]
    assert (confirmed["type"], confirmed["command_id"]) == (
        "open_confirmed",
        result["id"],
    )
    feeder.run(90)
    assert feeder.flap_states() == ["closed", "closed"]


def test_manual_close_lasts_until_next_feeding(feeder: Feeder) -> None:
    """The schedule does not reopen a flap that was closed by hand."""
    feeder.run_until("10:03")
    feeder.command("close")
    feeder.run_until("10:14")
    assert feeder.flap_states() == ["closed", "closed"]
    feeder.run_until("14:02")
    assert feeder.flap_states() == ["open", "open"]


def test_stop_and_reverse(feeder: Feeder) -> None:
    """Reversing pauses the motor, and stop halts it halfway."""
    feeder.command("open", 1)
    feeder.run(5)
    feeder.command("close", 1)
    assert feeder.hardware.flaps[1].motor is None
    feeder.run(1)
    assert feeder.hardware.flaps[1].motor == "close"
    feeder.command("stop")
    assert feeder.hardware.flaps[1].motor is None
    feeder.run(1)
    assert feeder.flap_states()[0] == "stopped"


def test_pause_after_stop(feeder: Feeder) -> None:
    """The motor also pauses when it was stopped before it reverses."""
    feeder.command("open", 1)
    feeder.run(5)
    feeder.command("stop", 1)
    feeder.command("close", 1)
    assert feeder.hardware.flaps[1].motor is None
    feeder.run(1)
    assert feeder.hardware.flaps[1].motor == "close"


def test_flap_that_does_not_close(feeder: Feeder) -> None:
    """A flap that is still open after closing is not reported as closed."""
    feeder.command("open", 1)
    feeder.run(30)
    feeder.hardware.flaps[1].jammed = True
    feeder.command("close", 1)
    feeder.run(30)
    assert feeder.events(1)[-2:] == ["closing", "close_failed"]
    assert feeder.state["flaps"][0]["fault"] == "close_timeout"
    assert feeder.hardware.flaps[1].motor is None


def test_no_movement_while_restarting(feeder: Feeder) -> None:
    """A command just before the restart does not start a motor."""
    feeder.command("reboot")
    feeder.command("open")
    assert all(flap.motor is None for flap in feeder.hardware.flaps.values())


@pytest.mark.closed_sensor
def test_closed_sensor_confirms_closing(feeder: Feeder) -> None:
    """With a closed sensor, closing is measured instead of assumed."""
    feeder.hardware.flaps[1].closed_sensor = True
    feeder.command("open", 1, duration_min=1)
    feeder.run(120)
    assert feeder.events(1)[-1] == "close_confirmed"


@pytest.mark.closed_sensor
def test_sensor_conflict(feeder: Feeder) -> None:
    """Both sensors active at once is a fault."""
    feeder.hardware.flaps[1].closed_sensor = True
    feeder.hardware.flaps[1].closed_sensor_stuck = True
    feeder.command("open", 1)
    feeder.run(30)
    assert feeder.state["flaps"][0]["fault"] == "sensor_conflict"
    assert feeder.events(1)[-1] == "open_failed"


def test_command_is_executed_once(feeder: Feeder) -> None:
    """A repeated command gets the same answer without a new action."""
    command = {
        "id": "same-command",
        "expires": int(feeder.now) + 15,
        "action": "open",
        "flap": 1,
    }
    feeder.send("command", command)
    feeder.send("command", command)
    assert len(feeder.of("command/result")) == 2
    assert feeder.events() == ["opening"]


def test_retained_command_is_ignored(feeder: Feeder) -> None:
    """A retained command never moves a flap."""
    command = {
        "id": "old-command",
        "expires": int(feeder.now) + 15,
        "action": "open",
        "flap": 1,
    }
    feeder.send("command", command, retained=True)
    assert feeder.messages == []


@pytest.mark.parametrize("offset", [-1, 31])
def test_command_expiry(feeder: Feeder, offset: int) -> None:
    """Old commands and commands too far ahead are refused, except stop."""
    expires = int(feeder.now) + offset
    assert feeder.command("open", expires=expires)["reason"] == "expired"
    assert feeder.command("stop", expires=expires)["status"] == "accepted"


def test_invalid_command(feeder: Feeder) -> None:
    """An invalid command is answered only if the id is readable."""
    assert feeder.command("open", 3)["reason"] == "invalid"
    feeder.messages.clear()
    feeder.device.handle_message("command", b"\xff{", retained=False)
    feeder.send("command", ["open"])
    assert feeder.messages == []


def test_reboot(feeder: Feeder) -> None:
    """A reboot is refused while moving and confirmed after the restart."""
    feeder.command("open", 1)
    assert feeder.command("reboot")["reason"] == "busy"
    feeder.run(30)
    result = feeder.command("reboot")
    assert result["status"] == "accepted"
    assert feeder.messages[-1] == ("availability", "offline", True)
    assert feeder.device.restart_requested
    feeder.now += 3
    feeder.boot("command")
    feeder.acknowledge(0)
    boot = feeder.of("event")[-1]
    assert (boot["type"], boot["reason"], boot["command_id"]) == (
        "boot",
        "command",
        result["id"],
    )
    feeder.run(30)
    assert feeder.flap_states() == ["open", "closed"]
    feeder.run(15 * 60)
    assert feeder.flap_states() == ["closed", "closed"]


def test_restart_does_not_move_closed_flaps(feeder: Feeder) -> None:
    """A closed flap stays put after a power cycle."""
    feeder.boot()
    feeder.run(120)
    assert feeder.events() == ["boot"]


def test_power_loss_while_moving(feeder: Feeder) -> None:
    """After losing power halfway, the feeding continues."""
    feeder.run_until("10:00")
    feeder.command("feed", feeding=int(feeder.now))
    feeder.run(5)
    feeder.now += 60
    feeder.boot()
    assert feeder.flap_states() == ["unknown", "unknown"]
    feeder.run(40)
    assert feeder.flap_states() == ["open", "open"]


@pytest.mark.parametrize(
    ("boot_at", "expected"), [("10:30", "power_loss"), ("09:30", "no_time")]
)
def test_missed_feeding_reason(feeder: Feeder, boot_at: str, expected: str) -> None:
    """Missed feedings are reported with their cause and not caught up."""
    feeder.now = local(f"2026-12-28 {boot_at}")
    feeder.synced = False
    feeder.boot()
    feeder.run_until("11:00")
    assert "feeding_missed" not in feeder.events()
    feeder.synced = True
    feeder.run(5)
    assert feeder.events() == ["boot", "feeding_missed"]
    assert feeder.of("event")[-1]["reason"] == expected


def test_open_flap_closes_without_clock(feeder: Feeder) -> None:
    """Without a clock an open flap closes, and reopens once time is known."""
    feeder.run_until("10:02")
    feeder.synced = False
    feeder.boot()
    feeder.run(50)
    assert feeder.flap_states() == ["open", "open"]
    assert feeder.command("open")["reason"] == "no_time"
    feeder.run(60)
    assert feeder.flap_states() == ["closed", "closed"]
    feeder.synced = True
    feeder.run(60)
    assert feeder.flap_states() == ["open", "open"]


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"revision": 1}, None),
        ({"revision": 0}, "invalid"),
        ({"schedule": ["14:00", "10:00"]}, "invalid_schedule"),
        ({"schedule": ["10:00", "10:00"]}, "invalid_schedule"),
        ({"schedule": ["10:00", "10:19"]}, "overlap"),
        ({"schedule": ["00:00", "23:50"]}, "overlap"),
        ({"schedule": []}, "invalid"),
        ({"feed_duration_min": 61}, "invalid"),
    ],
)
def test_refused_config(
    feeder: Feeder, changes: dict[str, Any], reason: str | None
) -> None:
    """A refused configuration changes nothing and is reported."""
    before = feeder.device.config
    feeder.configure(**changes)
    assert feeder.device.config == before
    reasons = {event["reason"] for event in feeder.of("event")}
    assert reasons == ({reason} if reason else set())


def test_stale_config(feeder: Feeder) -> None:
    """An older revision is refused and reported once."""
    feeder.configure()
    feeder.messages.clear()
    feeder.configure(revision=1)
    feeder.configure(revision=1)
    assert feeder.events() == ["config_rejected"]
    assert feeder.of("config/state")[-1]["last_rejected"] == {
        "revision": 1,
        "reason": "stale_revision",
    }


@pytest.mark.parametrize(
    "changes",
    [{"enabled": False}, {"schedule": ["14:00"]}, {"feed_duration_min": 1}],
)
def test_config_change_ends_feeding(feeder: Feeder, changes: dict[str, Any]) -> None:
    """Flaps close when the new configuration has no feeding now."""
    feeder.run_until("10:05")
    feeder.configure(**changes)
    feeder.run(40)
    assert feeder.flap_states() == ["closed", "closed"]


def test_config_change_starts_feeding(feeder: Feeder) -> None:
    """Flaps open when the new configuration has a feeding now."""
    feeder.configure(schedule=["09:00"])
    feeder.run(40)
    assert feeder.flap_states() == ["open", "open"]


def test_reenabling_reports_no_missed_feedings(feeder: Feeder) -> None:
    """Feedings skipped on purpose are not missed."""
    feeder.configure(enabled=False)
    feeder.run_until("11:00")
    assert feeder.state["next_feeding"] is None
    feeder.configure()
    feeder.run(10)
    assert "feeding_missed" not in feeder.events()


def test_event_acknowledgement(feeder: Feeder) -> None:
    """Acknowledged events are dropped and others are repeated."""
    feeder.command("open", 1)
    feeder.run(30)
    last = feeder.of("event")[-1]["seq"]
    feeder.acknowledge(last - 1)
    feeder.messages.clear()
    feeder.acknowledge(last - 1)
    assert [event["seq"] for event in feeder.of("event")] == [last]
    feeder.messages.clear()
    feeder.run(61)
    assert [event["seq"] for event in feeder.of("event")] == [last]
    feeder.acknowledge(last)
    feeder.messages.clear()
    feeder.run(61)
    assert feeder.of("event") == []
    assert feeder.state["oldest_seq"] == feeder.state["last_seq"] + 1


def test_event_buffer_drops_oldest(feeder: Feeder) -> None:
    """The buffer is limited and the state shows what is left."""
    for _ in range(70):
        feeder.command("stop")
    feeder.run(1)
    assert feeder.state["last_seq"] - feeder.state["oldest_seq"] == 63


@pytest.mark.parametrize(
    ("day", "schedule", "expected"),
    [
        pytest.param("2027-03-28", ["02:30"], ["03:00+02:00"], id="spring"),
        pytest.param("2026-10-25", ["02:30"], ["02:30+02:00"], id="autumn"),
        pytest.param("2026-12-28", ["00:00"], ["00:00+01:00"], id="midnight"),
    ],
)
def test_daylight_saving(day: str, schedule: list[str], expected: list[str]) -> None:
    """A feeding runs exactly once on days when the clock changes."""
    start = local(f"{day} 00:00") - 1
    end = local(f"{day} 23:59")
    feedings = feedings_between(schedule, 15, start, end)
    starts = [
        datetime.fromtimestamp(feeding.start, TIMEZONE).isoformat(timespec="minutes")
        for feeding in feedings
    ]
    assert starts == [f"{day}T{moment}" for moment in expected]


def test_schedule_minimum_gap() -> None:
    """Exactly five minutes between feedings is allowed."""
    assert check_schedule(["10:00", "10:20"], 15) is None


def test_first_ack_after_connecting_resends(feeder: Feeder) -> None:
    """Events from the time without connection follow a delayed confirmation."""
    feeder.hardware.emergency_stop_pressed = True
    feeder.run(1)
    seen = feeder.device._seq
    feeder.device.on_disconnect()
    feeder.hardware.emergency_stop_pressed = False
    feeder.run(1)
    feeder.device.on_connect()
    feeder.messages.clear()
    feeder.acknowledge(seen)
    events = [data for topic, data, _ in feeder.messages if topic == "event"]
    assert [event["type"] for event in events] == ["emergency_stop_released"]

    # Later confirmations do not repeat events that are still under way.
    feeder.hardware.emergency_stop_pressed = True
    feeder.run(1)
    feeder.messages.clear()
    feeder.acknowledge(seen + 1)
    assert not [topic for topic, _, _ in feeder.messages if topic == "event"]


def _openings(feeder: Feeder) -> list[tuple[str, float]]:
    """Return source and delay in seconds of the openings at 10:00."""
    start = local("2026-12-28 10:00")
    unique = {event["seq"]: event for event in feeder.of("event")}
    return [
        (event["source"], event["ts"] - start)
        for event in unique.values()
        if event["type"] == "opening" and event["attempt"] == 1
    ]


def test_home_assistant_starts_feeding(feeder: Feeder) -> None:
    """An early command waits for the moment and starts the feeding once."""
    start = int(local("2026-12-28 10:00"))
    feeder.run(start - 10 - feeder.now)
    assert feeder.command("feed", feeding=start)["status"] == "accepted"
    feeder.run(5)
    assert feeder.flap_states() == ["closed", "closed"]
    feeder.run(60)
    assert _openings(feeder) == [("command", 0), ("command", 0)]
    assert feeder.command("feed", feeding=start)["status"] == "accepted"
    feeder.run_until("10:20")
    assert len(_openings(feeder)) == 2
    assert feeder.flap_states() == ["closed", "closed"]
    assert feeder.state["last_feeding"] == {"ts": start, "result": "confirmed"}


def test_feeder_takes_over_when_home_assistant_is_silent(feeder: Feeder) -> None:
    """A connected feeder waits, but the animals are always fed."""
    feeder.run_until("10:01")
    assert _openings(feeder) == [("schedule", 30), ("schedule", 30)]
    feeder.run_until("10:15:05")
    assert feeder.flap_states() == ["closing", "closing"]


def test_feeder_takes_over_without_connection(feeder: Feeder) -> None:
    """Without a connection the feeding starts on time."""
    feeder.device.on_disconnect()
    feeder.run_until("10:01")
    feeder.device.on_connect()
    feeder.acknowledge(0)
    assert _openings(feeder) == [("schedule", 0), ("schedule", 0)]


@pytest.mark.parametrize("moment", ["09:00", "10:01", "14:00"])
def test_unknown_feeding(feeder: Feeder, moment: str) -> None:
    """Only a feeding of the schedule that is due can be started."""
    feeder.run_until("09:59:50")
    feeding = int(local(f"2026-12-28 {moment}"))
    assert feeder.command("feed", feeding=feeding)["reason"] == "unknown_feeding"
