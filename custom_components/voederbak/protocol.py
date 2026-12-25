"""Messages of the feeder protocol v1, independent of Home Assistant.

See protocol/v1/README.md in the repository. Unknown fields are ignored and
unknown values are read as unknown, so newer firmware keeps working.
"""

from dataclasses import asdict, dataclass
from enum import StrEnum
import json
import re
from typing import Any

PROTOCOL_VERSION = 1
TOPIC_PREFIX = "voederbak"

AVAILABILITY = "availability"
COMMAND = "command"
COMMAND_RESULT = "command/result"
CONFIG_SET = "config/set"
CONFIG_STATE = "config/state"
INFO = "info"
STATE = "state"

ONLINE = "online"

# The feeder answers within RESULT_TIMEOUT. The expiry is longer, to allow for
# a small difference between the clocks.
RESULT_TIMEOUT = 5
COMMAND_LIFETIME = 15

MAX_DURATION = 60
MAX_FEEDINGS = 24

_DEVICE_ID = re.compile(r"[0-9a-f]{12}")
_MOMENT = re.compile(r"([01]?[0-9]|2[0-3]):([0-5][0-9])")


class ProtocolError(ValueError):
    """A message does not follow the protocol."""


class UnsupportedProtocolError(ProtocolError):
    """The feeder uses another protocol version."""


class Action(StrEnum):
    """What a command does."""

    OPEN = "open"
    CLOSE = "close"
    STOP = "stop"


class FlapState(StrEnum):
    """Movement or position of a flap."""

    OPENING = "opening"
    OPEN = "open"
    CLOSING = "closing"
    CLOSED = "closed"
    STOPPED = "stopped"
    UNKNOWN = "unknown"


class PositionSource(StrEnum):
    """How certain the position is."""

    CONFIRMED = "confirmed"
    ASSUMED = "assumed"
    NONE = "none"


class Fault(StrEnum):
    """Why a flap is blocked."""

    OPEN_TIMEOUT = "open_timeout"
    CLOSE_TIMEOUT = "close_timeout"
    SENSOR_CONFLICT = "sensor_conflict"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class Info:
    """Identity of a feeder."""

    id: str
    model: str
    hw_version: str
    fw_version: str
    flaps: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class Flap:
    """Status of one flap."""

    state: FlapState
    position_source: PositionSource
    fault: Fault | None


@dataclass(frozen=True, slots=True)
class CommandResult:
    """Answer to a command; reason is None when accepted."""

    id: str
    accepted: bool
    reason: str | None


@dataclass(frozen=True, slots=True)
class Settings:
    """Complete configuration of a feeder."""

    revision: int
    enabled: bool
    feed_duration_min: int
    schedule: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Rejection:
    """The last configuration that the feeder refused."""

    revision: int
    reason: str


def topic(device_id: str, name: str) -> str:
    """Return the full topic of a feeder."""
    return f"{TOPIC_PREFIX}/{device_id}/{name}"


def _load(payload: str | bytes) -> dict[str, Any]:
    try:
        data = json.loads(payload)
    except ValueError as err:
        raise ProtocolError("not valid JSON") from err
    if not isinstance(data, dict):
        raise ProtocolError("not a JSON object")
    return data


def _get[T](data: Any, key: str, kind: type[T]) -> T:
    value = data.get(key) if isinstance(data, dict) else None
    # A bool is an int in Python, but not in JSON.
    if not isinstance(value, kind) or isinstance(value, bool) != (kind is bool):
        raise ProtocolError(f"missing or invalid field {key}")
    return value


def _known[E: StrEnum](kind: type[E], value: Any, unknown: E) -> E:
    try:
        return kind(value)
    except ValueError:
        return unknown


def parse_info(info_topic: str, payload: str | bytes) -> Info:
    """Parse the info message and check that it belongs to its topic."""
    data = _load(payload)
    # Check this first, because another version may have other fields.
    if _get(data, "protocol", int) != PROTOCOL_VERSION:
        raise UnsupportedProtocolError(f"unsupported protocol {data['protocol']}")
    device_id = _get(data, "id", str)
    if not _DEVICE_ID.fullmatch(device_id) or info_topic != topic(device_id, INFO):
        raise ProtocolError("id does not match the topic")
    flaps = tuple(_get(flap, "id", int) for flap in _get(data, "flaps", list))
    if not flaps or len(set(flaps)) != len(flaps):
        raise ProtocolError("missing or duplicate flaps")
    return Info(
        id=device_id,
        model=_get(data, "model", str),
        hw_version=_get(data, "hw_version", str),
        fw_version=_get(data, "fw_version", str),
        flaps=flaps,
    )


def parse_state(payload: str | bytes) -> dict[int, Flap]:
    """Parse the state message into the status per flap."""
    return {
        _get(flap, "id", int): Flap(
            state=_known(FlapState, flap.get("state"), FlapState.UNKNOWN),
            position_source=_known(
                PositionSource, flap.get("position_source"), PositionSource.NONE
            ),
            fault=(
                None
                if flap.get("fault") is None
                else _known(Fault, flap["fault"], Fault.UNKNOWN)
            ),
        )
        for flap in _get(_load(payload), "flaps", list)
    }


def parse_command_result(payload: str | bytes) -> CommandResult:
    """Parse the answer to a command."""
    data = _load(payload)
    accepted = _get(data, "status", str) == "accepted"
    return CommandResult(
        id=_get(data, "id", str),
        accepted=accepted,
        reason=None if accepted else str(data.get("reason")),
    )


def parse_moment(text: str) -> str:
    """Return a local time as HH:MM."""
    if not (match := _MOMENT.fullmatch(text)):
        raise ProtocolError(f"invalid time {text}")
    return f"{int(match[1]):02}:{match[2]}"


def parse_config(payload: str | bytes) -> tuple[Settings, Rejection | None]:
    """Parse the configuration that the feeder uses."""
    data = _load(payload)
    rejected = data.get("last_rejected")
    return (
        Settings(
            revision=_get(data, "revision", int),
            enabled=_get(data, "enabled", bool),
            feed_duration_min=_get(data, "feed_duration_min", int),
            schedule=tuple(
                parse_moment(str(moment)) for moment in _get(data, "schedule", list)
            ),
        ),
        None
        if rejected is None
        else Rejection(_get(rejected, "revision", int), str(rejected.get("reason"))),
    )


def build_config(settings: Settings) -> str:
    """Return the payload with the complete configuration."""
    return json.dumps(asdict(settings))


def build_command(command_id: str, now: float, action: Action, flap: int) -> str:
    """Return the payload of a command."""
    return json.dumps(
        {
            "id": command_id,
            "expires": int(now) + COMMAND_LIFETIME,
            "action": action,
            "flap": flap,
        }
    )
