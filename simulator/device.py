"""Behaviour of the feeder, without network or real time.

The caller drives the device with tick() and handle_message() and passes the
time, so the same code runs in real time and in tests with a fake clock.
"""

from collections import OrderedDict
from collections.abc import Callable
from functools import cache
import json
from pathlib import Path
import secrets
from typing import Any

from jsonschema import Draft202012Validator

from .hardware import Direction, Flash, Hardware
from .schedule import Feeding, check_schedule, feedings_between

PROTOCOL_VERSION = 1
SCHEMAS = Path(__file__).parent.parent / "protocol" / "v1" / "schemas"

OPEN_TIMEOUT = {1: 20.0, 2: 30.0}
CLOSE_TIME = {1: 19.0, 2: 27.0}
MAX_ATTEMPTS = 3
MOTOR_PAUSE = 0.5
CLOCK_GRACE = 60
STATE_INTERVAL = 60
EVENT_RESEND_INTERVAL = 60
EVENT_BUFFER_SIZE = 64
COMMAND_MEMORY = 16
MAX_COMMAND_AGE = 30
MAX_PAYLOAD_BYTES = 2048
MAX_UINT32 = 2**32 - 1
# How long a connected feeder waits for Home Assistant to start a feeding.
FEED_GRACE = 30
MISSED_LOOKBACK = 24 * 60 * 60

DEFAULT_CONFIG: dict[str, Any] = {
    "revision": 0,
    "enabled": True,
    "feed_duration_min": 15,
    "schedule": [
        "01:00",
        "04:00",
        "07:00",
        "10:00",
        "13:00",
        "16:00",
        "19:00",
        "22:00",
    ],
}

type Publish = Callable[[str, str, bool], None]


@cache
def _validator(name: str) -> Draft202012Validator:
    schema = json.loads((SCHEMAS / f"{name}.schema.json").read_text())
    return Draft202012Validator(schema)


def _is_valid(name: str, payload: Any) -> bool:
    return _validator(name).is_valid(payload)


def _parse(payload: bytes) -> Any:
    if len(payload) > MAX_PAYLOAD_BYTES:
        return None
    try:
        return json.loads(payload)
    except ValueError:
        return None


class FlapControl:
    """Control state of one flap."""

    def __init__(self) -> None:
        """Start with an unknown position."""
        self.state = "unknown"
        self.source = "none"
        self.fault: str | None = None
        self.open_until: float | None = None
        self.hold: str | None = None
        self.moving: Direction | None = None
        self.motor_starts_at = 0.0
        self.motor_off_since = 0.0
        self.attempt = 0
        self.move_source = "system"
        self.command_id: str | None = None

    def dump(self) -> dict[str, Any]:
        """Return what must survive a restart."""
        at_end = self.state in ("open", "closed", "stopped")
        return {
            "state": self.state if at_end else "unknown",
            "source": self.source if at_end else "none",
            "fault": self.fault,
            "open_until": self.open_until,
            "hold": self.hold,
        }

    def load(self, data: dict[str, Any]) -> None:
        """Restore what survived a restart."""
        self.state = data["state"]
        self.source = data["source"]
        self.fault = data["fault"]
        self.open_until = data["open_until"]
        self.hold = data["hold"]


class Device:
    """The feeder from boot until the next restart."""

    def __init__(
        self,
        device_id: str,
        hardware: Hardware,
        flash: Flash,
        publish: Publish,
        now: float,
        boot_reason: str = "power_on",
    ) -> None:
        """Boot the feeder."""
        self.id = device_id
        self.hardware = hardware
        self.restart_requested = False
        self.connected = False
        self._resend_on_ack = False
        self._flash = flash
        self._publish_raw = publish
        self._now = now
        self._booted_at = now
        self._ordered: dict[str, Any] | None = None
        self._synced = False
        self._boot_settled = False
        self._last_state = 0.0
        self._last_content: dict[str, Any] | None = None
        self._last_resend = now
        self._results: OrderedDict[str, dict[str, Any]] = OrderedDict()

        stored = flash.load()
        self.config: dict[str, Any] = stored.get("config", DEFAULT_CONFIG)
        self._last_rejected = stored.get("last_rejected")
        self._log_id: str = stored.get("log_id") or secrets.token_hex(4)
        self._seq: int = stored.get("seq", 0)
        self._acked: int = stored.get("acked", 0)
        self._events: list[dict[str, Any]] = stored.get("events", [])
        self._latched: bool = stored.get("latched", False)
        self._last_feeding = stored.get("last_feeding")
        self._feeding = stored.get("feeding")
        self._handled_start: int | None = stored.get("handled_start")
        self._checked_until: float | None = stored.get("checked_until")
        self._blocked: dict[str, Any] | None = stored.get("blocked")
        reboot_command_id = stored.get("reboot_command_id")

        self.flaps = {flap_id: FlapControl() for flap_id in hardware.flaps}
        for flap_id, flap in self.flaps.items():
            if data := stored.get("flaps", {}).get(str(flap_id)):
                flap.load(data)

        hardware.motors_off()
        if boot_reason == "power_on":
            self._latched = False
            for flap in self.flaps.values():
                flap.fault = None
        for flap_id, flap in self.flaps.items():
            flap.motor_off_since = now
            self._read_position_at_boot(flap_id, flap)

        from_command = boot_reason == "command"
        self._emit(
            "boot",
            "command" if from_command else "system",
            command_id=reboot_command_id if from_command else None,
            reason=boot_reason,
        )
        self._pressed = False
        self._check_emergency_stop()
        self._reboot_command_id: str | None = None
        self._save()

    def _read_position_at_boot(self, flap_id: int, flap: FlapControl) -> None:
        physical = self.hardware.flaps[flap_id]
        if physical.at_open_sensor:
            flap.state, flap.source = "open", "confirmed"
        elif physical.at_closed_sensor:
            flap.state, flap.source = "closed", "confirmed"
        elif flap.state == "open" or (
            flap.state == "closed" and physical.closed_sensor
        ):
            flap.state, flap.source = "unknown", "none"

    def _save(self) -> None:
        self._flash.save(
            {
                "config": self.config,
                "last_rejected": self._last_rejected,
                "log_id": self._log_id,
                "seq": self._seq,
                "acked": self._acked,
                "events": self._events,
                "latched": self._latched or self._pressed,
                "last_feeding": self._last_feeding,
                "feeding": self._feeding,
                "handled_start": self._handled_start,
                "checked_until": self._checked_until,
                "blocked": self._blocked,
                "reboot_command_id": self._reboot_command_id,
                "flaps": {str(key): flap.dump() for key, flap in self.flaps.items()},
            }
        )

    # Publishing

    def _publish(self, topic: str, payload: Any, *, retain: bool = False) -> None:
        if self.connected:
            text = payload if isinstance(payload, str) else json.dumps(payload)
            self._publish_raw(topic, text, retain)

    def on_connect(self) -> None:
        """Announce the feeder after connecting to the broker."""
        self.connected = True
        self._resend_on_ack = True
        self._last_resend = self._now
        self._publish("info", self._info(), retain=True)
        self._publish_config()
        self._publish_state()
        self._publish("availability", "online", retain=True)

    def on_disconnect(self) -> None:
        """Handle a lost connection."""
        self.connected = False

    def _info(self) -> dict[str, Any]:
        return {
            "protocol": PROTOCOL_VERSION,
            "id": self.id,
            "model": "Voederbak simulator",
            "hw_version": "sim",
            "fw_version": "0.1.0",
            "timezone": "Europe/Amsterdam",
            "flaps": [
                {"id": flap_id, "closed_sensor": flap.closed_sensor}
                for flap_id, flap in self.hardware.flaps.items()
            ],
        }

    def _publish_config(self) -> None:
        payload = {**self.config, "last_rejected": self._last_rejected}
        self._publish("config/state", payload, retain=True)

    def _state_content(self) -> dict[str, Any]:
        """Return the part of the state that is published on change."""
        if self._pressed:
            emergency_stop = "pressed"
        else:
            emergency_stop = "latched" if self._latched else "released"
        return {
            "time_synced": self._synced,
            "emergency_stop": emergency_stop,
            "flaps": [
                {
                    "id": flap_id,
                    "state": flap.state,
                    "position_source": flap.source,
                    "fault": flap.fault,
                }
                for flap_id, flap in self.flaps.items()
            ],
            "next_feeding": self._next_feeding(),
            "last_feeding": self._last_feeding,
            "log_id": self._log_id,
            "oldest_seq": self._events[0]["seq"] if self._events else self._seq + 1,
            "last_seq": self._seq,
        }

    def _publish_state(self) -> None:
        content = self._state_content()
        self._last_content = content
        self._last_state = self._now
        payload = {
            "ts": self._timestamp(),
            **content,
            "uptime_s": int(self._now - self._booted_at),
            "rssi": -60,
        }
        self._publish("state", payload, retain=True)

    def _timestamp(self) -> int | None:
        return int(self._now) if self._synced else None

    def _emit(
        self,
        event_type: str,
        source: str,
        *,
        flap: int | None = None,
        command_id: str | None = None,
        **extra: Any,
    ) -> None:
        self._seq += 1
        event = {
            "log_id": self._log_id,
            "seq": self._seq,
            "ts": self._timestamp(),
            "type": event_type,
            "source": source,
            "command_id": command_id,
            "flap": flap,
            **extra,
        }
        self._events = [*self._events, event][-EVENT_BUFFER_SIZE:]
        self._publish("event", event)

    def _resend_events(self) -> None:
        self._last_resend = self._now
        for event in self._events:
            self._publish("event", event)

    # Time

    def tick(self, now: float, *, clock_synced: bool) -> None:
        """Advance the feeder to the given time."""
        self.hardware.advance(max(0.0, now - self._now))
        self._now = now
        newly_synced = clock_synced and not self._synced
        self._synced = clock_synced

        self._check_emergency_stop()
        for flap_id in self.flaps:
            self._supervise(flap_id)

        if newly_synced and self._checked_until is None:
            self._rebase_schedule()
        self._run_schedule()
        if newly_synced or (
            not self._boot_settled and now - self._booted_at >= CLOCK_GRACE
        ):
            self._boot_settled = True
            self._reconcile()
        self._close_expired()
        self._finish_feeding()

        self._save()
        if (
            self._state_content() != self._last_content
            or now - self._last_state >= STATE_INTERVAL
        ):
            self._publish_state()
        if self._events and now - self._last_resend >= EVENT_RESEND_INTERVAL:
            self._resend_events()

    # Movement

    @property
    def _stopped_by_emergency(self) -> bool:
        return self._pressed or self._latched

    def _start_move(
        self,
        flap_id: int,
        direction: Direction,
        source: str,
        command_id: str | None = None,
    ) -> None:
        flap = self.flaps[flap_id]
        if self._stopped_by_emergency or flap.fault:
            return
        if flap.moving == direction:
            if command_id:
                flap.move_source, flap.command_id = source, command_id
            return
        if flap.moving is None and flap.state == (
            "open" if direction == "open" else "closed"
        ):
            if command_id:
                self._emit_arrival(flap_id, direction, source, command_id, 1)
            return
        self._motor_off(flap_id)
        flap.move_source, flap.command_id = source, command_id
        pause = max(0.0, flap.motor_off_since + MOTOR_PAUSE - self._now)
        self._begin_attempt(flap_id, direction, 1, pause)

    def _begin_attempt(
        self, flap_id: int, direction: Direction, attempt: int, delay: float
    ) -> None:
        flap = self.flaps[flap_id]
        self.hardware.flaps[flap_id].motor = None if delay else direction
        flap.moving = direction
        flap.attempt = attempt
        flap.motor_starts_at = self._now + delay
        flap.state = "opening" if direction == "open" else "closing"
        flap.source = "none"
        self._emit(
            flap.state,
            flap.move_source,
            flap=flap_id,
            command_id=flap.command_id,
            attempt=attempt,
        )

    def _supervise(self, flap_id: int) -> None:
        flap, physical = self.flaps[flap_id], self.hardware.flaps[flap_id]
        if physical.at_open_sensor and physical.at_closed_sensor:
            if flap.moving:
                self._fail(flap_id, "sensor_conflict")
            flap.fault = "sensor_conflict"
            return
        if flap.moving is None or self._now < flap.motor_starts_at:
            return
        physical.motor = flap.moving
        elapsed = self._now - flap.motor_starts_at
        if flap.moving == "open":
            arrived = physical.at_open_sensor
            limit = OPEN_TIMEOUT[flap_id]
        else:
            limit = CLOSE_TIME[flap_id]
            arrived = (
                physical.at_closed_sensor
                if physical.closed_sensor
                else elapsed >= limit
            )
        if arrived and flap.moving == "close" and physical.at_open_sensor:
            # No new attempt: that could wind the rope up the wrong way.
            self._fail(flap_id, "close_timeout")
        elif arrived:
            self._arrive(flap_id)
        elif elapsed >= limit:
            self._retry_or_fail(flap_id)

    def _motor_off(self, flap_id: int) -> None:
        physical = self.hardware.flaps[flap_id]
        if physical.motor is not None:
            physical.motor = None
            self.flaps[flap_id].motor_off_since = self._now

    def _arrive(self, flap_id: int) -> None:
        flap = self.flaps[flap_id]
        direction = flap.moving
        assert direction is not None
        self._motor_off(flap_id)
        flap.moving = None
        flap.state = "open" if direction == "open" else "closed"
        assumed = (
            direction == "close" and not self.hardware.flaps[flap_id].closed_sensor
        )
        flap.source = "assumed" if assumed else "confirmed"
        self._emit_arrival(
            flap_id, direction, flap.move_source, flap.command_id, flap.attempt
        )
        if direction == "open":
            self._feeding_result(flap_id, True)

    def _emit_arrival(
        self,
        flap_id: int,
        direction: Direction,
        source: str,
        command_id: str | None,
        attempt: int,
    ) -> None:
        if direction == "open":
            event_type = "open_confirmed"
        else:
            event_type = f"close_{self.flaps[flap_id].source}"
        self._emit(
            event_type, source, flap=flap_id, command_id=command_id, attempt=attempt
        )

    def _retry_or_fail(self, flap_id: int) -> None:
        flap = self.flaps[flap_id]
        assert flap.moving is not None
        if flap.attempt < MAX_ATTEMPTS:
            self._begin_attempt(flap_id, flap.moving, flap.attempt + 1, 0)
        else:
            self._fail(flap_id, f"{flap.moving}_timeout")

    def _fail(self, flap_id: int, fault: str) -> None:
        flap = self.flaps[flap_id]
        direction = flap.moving
        self._stop_motor(flap_id)
        flap.fault = fault
        self._emit(
            f"{direction}_failed",
            flap.move_source,
            flap=flap_id,
            command_id=flap.command_id,
            attempt=flap.attempt,
        )
        if direction == "open":
            self._feeding_result(flap_id, False)

    def _stop_motor(self, flap_id: int) -> bool:
        """Stop the motor and return if it was moving."""
        flap = self.flaps[flap_id]
        self._motor_off(flap_id)
        if flap.moving is None:
            return False
        flap.moving = None
        flap.state, flap.source = "stopped", "none"
        return True

    def _check_emergency_stop(self) -> None:
        pressed = self.hardware.emergency_stop_pressed
        if pressed == self._pressed:
            return
        self._pressed = pressed
        if not pressed:
            self._emit("emergency_stop_released", "local")
            return
        self._latched = True
        self._emit("emergency_stop_pressed", "local")
        for flap_id, flap in self.flaps.items():
            command_id = flap.command_id
            if self._stop_motor(flap_id):
                self._emit("stopped", "local", flap=flap_id, command_id=command_id)

    def _should_be_open(self, flap: FlapControl) -> bool:
        return (
            self._synced and flap.open_until is not None and self._now < flap.open_until
        )

    def _reconcile(self) -> None:
        """Bring every flap to the position it should have now."""
        for flap_id, flap in self.flaps.items():
            direction: Direction = "open" if self._should_be_open(flap) else "close"
            self._start_move(flap_id, direction, "system")

    def _close_expired(self) -> None:
        if not self._synced or self._stopped_by_emergency:
            return
        for flap_id, flap in self.flaps.items():
            if flap.open_until is None or self._now < flap.open_until or flap.fault:
                continue
            source = "schedule" if flap.hold == "schedule" else "system"
            flap.open_until = flap.hold = None
            self._start_move(flap_id, "close", source)

    # Schedule

    def _feedings(self, start: float, end: float) -> list[Feeding]:
        if not self.config["enabled"]:
            return []
        return feedings_between(
            self.config["schedule"], self.config["feed_duration_min"], start, end
        )

    def _next_feeding(self) -> int | None:
        if not self._synced:
            return None
        feedings = self._feedings(self._now, self._now + 2 * 24 * 60 * 60)
        return feedings[0].start if feedings else None

    def _current_feeding(self) -> Feeding | None:
        lookback = self.config["feed_duration_min"] * 60
        feedings = self._feedings(self._now - lookback, self._now)
        return feedings[-1] if feedings else None

    def _rebase_schedule(self) -> None:
        """Forget feedings before now, except one that is still running."""
        current = self._current_feeding()
        if current and current.start != self._handled_start:
            self._checked_until = current.start - 1
        else:
            self._checked_until = self._now

    def _run_schedule(self) -> None:
        if not self._synced or self._checked_until is None:
            return
        start = max(self._checked_until, self._now - MISSED_LOOKBACK)
        for feeding in self._feedings(start, self._now):
            if self._now >= feeding.end:
                self._miss_feeding(feeding)
            elif reason := self._block_reason():
                self._blocked = {"start": feeding.start, "reason": reason}
                break
            elif self._ordered and self._ordered["feeding"] == feeding.start:
                self._start_feeding(feeding, "command", self._ordered["id"])
            elif self.connected and self._now < feeding.start + FEED_GRACE:
                break
            else:
                self._start_feeding(feeding, "schedule")
            self._checked_until = feeding.start

    def _block_reason(self) -> str | None:
        if self._stopped_by_emergency:
            return "emergency_stop"
        if all(flap.fault for flap in self.flaps.values()):
            return "fault"
        return None

    def _miss_feeding(self, feeding: Feeding) -> None:
        if self._blocked and self._blocked["start"] == feeding.start:
            reason = self._blocked["reason"]
        else:
            reason = "power_loss" if feeding.end <= self._booted_at else "no_time"
        self._blocked = None
        self._last_feeding = {"ts": feeding.start, "result": "missed"}
        self._emit("feeding_missed", "schedule", reason=reason)

    def _start_feeding(
        self, feeding: Feeding, source: str, command_id: str | None = None
    ) -> None:
        self._blocked = None
        self._handled_start = feeding.start
        self._feeding = {
            "start": feeding.start,
            "end": feeding.end,
            "flaps": {str(flap_id): None for flap_id in self.flaps},
        }
        for flap_id, flap in self.flaps.items():
            flap.open_until = max(flap.open_until or 0, feeding.end)
            flap.hold = "schedule"
            if flap.fault:
                self._feeding_result(flap_id, False)
            elif flap.state == "open":
                self._feeding_result(flap_id, True)
            else:
                self._start_move(flap_id, "open", source, command_id)

    def _feeding_result(self, flap_id: int, opened: bool) -> None:
        if self._feeding:
            self._feeding["flaps"][str(flap_id)] = opened

    def _finish_feeding(self) -> None:
        if not self._feeding:
            return
        results = list(self._feeding["flaps"].values())
        ended = self._synced and self._now >= self._feeding["end"]
        if None in results and not ended:
            return
        if all(results):
            result = "confirmed"
        else:
            result = "partial" if any(results) else "failed"
        self._last_feeding = {"ts": self._feeding["start"], "result": result}
        self._feeding = None

    # Messages

    def handle_message(self, topic: str, payload: bytes, *, retained: bool) -> None:
        """Handle a message on a topic below voederbak/<id>/."""
        if self.restart_requested:
            return
        if topic == "config/set":
            self._handle_config(_parse(payload))
        elif topic == "command" and not retained:
            self._handle_command(_parse(payload))
        elif topic == "event/ack" and not retained:
            self._handle_ack(_parse(payload))
        self._save()

    def _handle_ack(self, ack: Any) -> None:
        if not _is_valid("event_ack", ack) or ack["log_id"] != self._log_id:
            return
        # After connecting, events may have been missed even if this one is new.
        resend = self._resend_on_ack or ack["seq"] <= self._acked
        self._resend_on_ack = False
        self._acked = max(self._acked, min(ack["seq"], self._seq))
        self._events = [event for event in self._events if event["seq"] > self._acked]
        if resend:
            self._resend_events()

    def _handle_config(self, config: Any) -> None:
        revision = config.get("revision") if isinstance(config, dict) else None
        if type(revision) is not int or not 1 <= revision <= MAX_UINT32:
            self._reject_config(0, "invalid")
            return
        if revision == self.config["revision"]:
            return
        if revision < self.config["revision"]:
            self._reject_config(revision, "stale_revision")
            return
        schedule = config.get("schedule")
        if isinstance(schedule, list) and any(
            moment in schedule[:index] for index, moment in enumerate(schedule)
        ):
            self._reject_config(revision, "invalid_schedule")
            return
        if not _is_valid("config_set", config):
            self._reject_config(revision, "invalid")
            return
        if reason := check_schedule(schedule, config["feed_duration_min"]):
            self._reject_config(revision, reason)
            return
        self._apply_config({key: config[key] for key in DEFAULT_CONFIG})

    def _reject_config(self, revision: int, reason: str) -> None:
        rejected = {"revision": revision, "reason": reason}
        if rejected != self._last_rejected:
            self._last_rejected = rejected
            self._emit("config_rejected", "command", revision=revision, reason=reason)
        self._publish_config()

    def _apply_config(self, config: dict[str, Any]) -> None:
        self.config = config
        self._last_rejected = None
        self._emit("config_applied", "command", revision=config["revision"])
        self._publish_config()
        self._blocked = None
        if not self._synced:
            self._checked_until = None
            return
        current = self._current_feeding()
        self._rebase_schedule()
        for flap in self.flaps.values():
            if flap.open_until is None:
                continue
            if not config["enabled"]:
                flap.open_until = self._now
            elif flap.hold == "schedule":
                flap.open_until = current.end if current else self._now
        if self._feeding and current:
            self._feeding["end"] = current.end

    def _handle_command(self, command: Any) -> None:
        if not _is_valid("command", command):
            command_id = command.get("id") if isinstance(command, dict) else None
            result = {"id": command_id, "status": "rejected", "reason": "invalid"}
            if _is_valid("command_result", result):
                self._publish("command/result", result)
            return
        command_id = command["id"]
        if previous := self._results.get(command_id):
            self._publish("command/result", previous)
            return
        reason = self._refuse_reason(command)
        result = {
            "id": command_id,
            "status": "rejected" if reason else "accepted",
            "reason": reason,
        }
        self._results[command_id] = result
        if len(self._results) > COMMAND_MEMORY:
            self._results.popitem(last=False)
        self._publish("command/result", result)
        if reason is None:
            self._execute(command)

    def _targets(self, command: dict[str, Any]) -> list[int]:
        return list(self.flaps) if command["flap"] is None else [command["flap"]]

    def _refuse_reason(self, command: dict[str, Any]) -> str | None:
        action = command["action"]
        if any(flap_id not in self.flaps for flap_id in self._targets(command)):
            return "invalid"
        if action == "stop":
            return None
        if not self._synced:
            return "no_time"
        if not self._now <= command["expires"] <= self._now + MAX_COMMAND_AGE:
            return "expired"
        if action == "reboot":
            moving = any(flap.moving for flap in self.flaps.values())
            return "busy" if moving else None
        if action == "reset_fault":
            return "emergency_stop" if self._pressed else None
        if self._stopped_by_emergency:
            return "emergency_stop"
        if all(self.flaps[flap_id].fault for flap_id in self._targets(command)):
            return "fault"
        if action == "feed":
            known = self._feedings(
                self._now - self.config["feed_duration_min"] * 60,
                self._now + MAX_COMMAND_AGE,
            )
            if command["feeding"] not in [feeding.start for feeding in known]:
                return "unknown_feeding"
        return None

    def _execute(self, command: dict[str, Any]) -> None:
        action, command_id = command["action"], command["id"]
        targets = [
            flap_id
            for flap_id in self._targets(command)
            if action in ("stop", "reset_fault") or not self.flaps[flap_id].fault
        ]
        if action == "feed":
            # A feeding that has already started is not started again.
            self._ordered = command
            self._run_schedule()
        elif action == "open":
            minutes = command.get("duration_min", self.config["feed_duration_min"])
            for flap_id in targets:
                flap = self.flaps[flap_id]
                flap.open_until, flap.hold = self._now + minutes * 60, "command"
                self._start_move(flap_id, "open", "command", command_id)
        elif action == "close":
            for flap_id in targets:
                flap = self.flaps[flap_id]
                flap.open_until = flap.hold = None
                self._start_move(flap_id, "close", "command", command_id)
        elif action == "stop":
            stopped = [flap_id for flap_id in targets if self._stop_motor(flap_id)]
            for flap_id in stopped or [command["flap"]]:
                self._emit("stopped", "command", flap=flap_id, command_id=command_id)
        elif action == "reset_fault":
            for flap_id in targets:
                self.flaps[flap_id].fault = None
            if command["flap"] is None:
                self._latched = False
            self._emit(
                "fault_reset", "command", flap=command["flap"], command_id=command_id
            )
            self._run_schedule()
            for flap_id in targets:
                flap = self.flaps[flap_id]
                direction: Direction = "open" if self._should_be_open(flap) else "close"
                self._start_move(flap_id, direction, "system")
        else:
            self._reboot_command_id = command_id
            self._save()
            self._publish("availability", "offline", retain=True)
            self.restart_requested = True
