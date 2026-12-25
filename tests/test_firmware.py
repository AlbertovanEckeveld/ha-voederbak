"""Compare the firmware with the simulator in random situations."""

from pathlib import Path
import random
from typing import Any

import pytest

from firmware.test.runner import FirmwareRunner

from .test_device import Feeder


def _step(choice: random.Random) -> tuple[str, Any]:
    """Return something that can happen to a feeder."""
    flap = choice.choice([1, 2])
    return choice.choice(
        [
            ("command", ("open", choice.choice([flap, None]))),
            ("command", ("close", choice.choice([flap, None]))),
            ("command", ("stop", choice.choice([flap, None]))),
            ("command", ("reset_fault", None)),
            ("feed", None),
            ("jam", (flap, choice.random() < 0.4)),
            ("stop button", choice.random() < 0.3),
            ("connection", choice.random() < 0.7),
            ("clock", choice.random() < 0.8),
            ("power", choice.choice(["power_on", "watchdog", "brownout"])),
            ("config", choice.choice([["10:00", "10:30"], ["09:30"], ["11:00"]])),
            ("config", choice.choice([["10:00", "10:05"], ["12:00", "11:00"]])),
            ("wait", None),
            ("wait", None),
        ]
    )


def _do(feeder: Feeder, what: str, value: Any) -> None:
    match what:
        case "command":
            feeder.command(value[0], value[1])
        case "feed" if feeding := feeder.state["next_feeding"]:
            feeder.run(max(0, min(1800, feeding - 5 - feeder.now)))
            feeder.command("feed", feeding=feeding)
        case "jam":
            feeder.hardware.flaps[value[0]].jammed = value[1]
        case "stop button":
            feeder.hardware.emergency_stop_pressed = value
        case "connection" if value:
            feeder.device.on_connect()
            feeder.acknowledge(0)
        case "connection":
            feeder.device.on_disconnect()
        case "clock":
            feeder.synced = value
        case "power":
            feeder.boot(value)
        case "config":
            feeder.configure(schedule=value)


def _story(feeder: Feeder, seed: int) -> list[Any]:
    """Return what the feeder says about a random series of situations."""
    choice = random.Random(seed)
    feeder.run(61)
    for _ in range(40):
        what, value = _step(choice)
        wait = choice.choice([0.5, 3, 25, 70, 400])
        if what not in ("command", "feed") or feeder.device.connected:
            _do(feeder, what, value)
        feeder.run(wait)

    story: list[Any] = []
    state = None
    last_boot = 0
    for topic, message, _ in feeder.messages:
        if topic in ("info", "availability"):
            continue
        data = {key: message[key] for key in message if key != "log_id"}
        if topic == "state":
            if data["uptime_s"] == 0:
                last_boot = data["last_seq"]
            # How often an unchanged state is repeated may differ.
            for key in ("ts", "rssi", "uptime_s"):
                del data[key]
            if data == state:
                continue
            state = data
        # The firmware forgets which command caused an event when it restarts.
        if topic == "event" and data["seq"] < last_boot:
            del data["command_id"]
        story.append((topic, data))
    return story


@pytest.mark.parametrize("seed", range(24))
def test_same_as_simulator(seed: int, firmware_program: Path, tmp_path: Path) -> None:
    """The firmware does the same as the simulator, in the same order."""
    expected = _story(Feeder(), seed)
    with FirmwareRunner(firmware_program, tmp_path) as runner:
        actual = _story(Feeder(runner.boot), seed)
    for index, (left, right) in enumerate(zip(expected, actual, strict=False)):
        assert left == right, f"message {index}"
    assert len(expected) == len(actual)
