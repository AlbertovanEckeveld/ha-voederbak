"""Simulated hardware: flaps, motors, sensors and flash storage."""

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any, Literal

type Direction = Literal["open", "close"]


@dataclass
class Flap:
    """A flap with its motor. Position runs from 0 (closed) to 1 (open)."""

    travel_time: float
    closed_sensor: bool = False
    position: float = 0.0
    motor: Direction | None = None
    jammed: bool = False
    open_sensor_broken: bool = False
    closed_sensor_stuck: bool = False

    def advance(self, seconds: float) -> None:
        """Move the flap for the given time."""
        if self.motor is None or self.jammed:
            return
        step = seconds / self.travel_time
        if self.motor == "close":
            step = -step
        self.position = min(1.0, max(0.0, self.position + step))

    @property
    def at_open_sensor(self) -> bool:
        """Return if the open sensor is active."""
        return self.position >= 1.0 and not self.open_sensor_broken

    @property
    def at_closed_sensor(self) -> bool:
        """Return if the closed sensor is fitted and active."""
        return self.closed_sensor and (self.closed_sensor_stuck or self.position <= 0.0)


@dataclass
class Hardware:
    """Everything that keeps its physical state when the ESP32 restarts."""

    flaps: dict[int, Flap] = field(
        default_factory=lambda: {1: Flap(travel_time=17), 2: Flap(travel_time=25)}
    )
    emergency_stop_pressed: bool = False

    def advance(self, seconds: float) -> None:
        """Move all flaps for the given time."""
        for flap in self.flaps.values():
            flap.advance(seconds)

    def motors_off(self) -> None:
        """Switch all relays off."""
        for flap in self.flaps.values():
            flap.motor = None


class Flash:
    """Persistent storage, optionally backed by a file."""

    def __init__(self, path: Path | None = None) -> None:
        """Load the stored data."""
        self._path = path
        self._data = path.read_text() if path and path.exists() else "{}"

    def load(self) -> dict[str, Any]:
        """Return a copy of the stored data."""
        return json.loads(self._data)

    def save(self, data: dict[str, Any]) -> None:
        """Store the data."""
        serialized = json.dumps(data)
        if serialized == self._data:
            return
        self._data = serialized
        if self._path:
            temporary = self._path.with_suffix(".tmp")
            temporary.write_text(serialized)
            temporary.replace(self._path)
