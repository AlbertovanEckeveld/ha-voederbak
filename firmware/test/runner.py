"""Run the real firmware on this computer, as a stand-in for the simulator."""

from collections.abc import Callable
import json
import os
from pathlib import Path
import shutil
import subprocess
from types import TracebackType
from typing import Any, Self

from simulator.hardware import Hardware

FIRMWARE = Path(__file__).parent.parent
RESET_REASONS = {"power_on": 0, "command": 1, "watchdog": 4, "brownout": 6, "other": 7}
ARDUINOJSON = (
    os.environ.get("ARDUINOJSON", ""),
    "~/Arduino/libraries/ArduinoJson/src",
    "~/.cache/voederbak-arduino/user/libraries/ArduinoJson/src",
)

type Publish = Callable[[str, str, bool], None]


def build(folder: Path) -> Path | str:
    """Compile the firmware, or return why that is not possible."""
    compiler = shutil.which("g++") or shutil.which("clang++")
    if compiler is None:
        return "needs a C++ compiler"
    candidates = [Path(path).expanduser() for path in ARDUINOJSON if path]
    library = next((path for path in candidates if path.is_dir()), None)
    if library is None:
        return "needs the Arduino library ArduinoJson"
    program = folder / "firmware"
    test, sketch = FIRMWARE / "test", FIRMWARE / "automatische_voederbak"
    subprocess.run(
        [
            *(compiler, "-std=c++20", "-g", "-O1", "-Wall", "-Wextra", "-Werror"),
            # The last one is a false alarm inside ArduinoJson.
            *("-Wno-extra-semi", "-Wno-maybe-uninitialized"),
            "-fsanitize=address,undefined",
            "-fno-sanitize-recover=all",
            *(f"-I{path}" for path in (test / "shim", sketch)),
            *("-isystem", str(library)),
            *(str(test / "host.cpp"), "-o", str(program)),
        ],
        check=True,
    )
    return program


class FirmwareDevice:
    """A running firmware with the interface of the simulated device."""

    def __init__(
        self,
        command: list[str],
        hardware: Hardware,
        publish: Publish,
        now: float,
    ) -> None:
        """Boot the firmware."""
        self.config: dict[str, Any] | None = None
        self.restart_requested = False
        self.connected = False
        self._seq = 0
        self._hardware = hardware
        self._publish = publish
        self._now = now
        hardware.motors_off()
        self.process = subprocess.Popen(
            [*command, str(now), self._pins()],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        )
        self._read()

    def _pins(self) -> str:
        """Return the levels of GPIO 0 to 10; active inputs are low."""
        flaps = self._hardware.flaps
        active = {
            5: flaps[1].at_open_sensor,
            7: flaps[2].at_open_sensor,
            10: self._hardware.emergency_stop_pressed,
        }
        return "".join("0" if active.get(pin) else "1" for pin in range(11))

    def _read(self) -> None:
        assert self.process.stdout
        while (line := self.process.stdout.readline().decode().rstrip("\n")) != ".":
            match line.split(" ", 3):
                case ["P", retain, topic, payload]:
                    if topic == "config/state":
                        self.config = json.loads(payload)
                        del self.config["last_rejected"]
                    self._publish(topic, payload, retain == "1")
                case ["R", relays, restarting, seq]:
                    for flap_id, pair in ((1, relays[:2]), (2, relays[2:])):
                        assert pair != "11", "both directions at the same time"
                        self._hardware.flaps[flap_id].motor = {
                            "00": None,
                            "10": "open",
                            "01": "close",
                        }[pair]
                    self.restart_requested = restarting == "1"
                    self._seq = int(seq)
                case _:
                    raise AssertionError(f"firmware stopped: {line!r}")

    def _send(self, data: bytes) -> None:
        assert self.process.stdin
        self.process.stdin.write(data)
        self.process.stdin.flush()
        self._read()

    def tick(self, now: float, *, clock_synced: bool) -> None:
        """Move the flaps and let the loop run once."""
        self._hardware.advance(max(0.0, now - self._now))
        self._now = now
        self._send(f"T {now} {clock_synced:d} {self._pins()}\n".encode())

    def on_connect(self) -> None:
        """Tell that the broker is connected."""
        self.connected = True
        self._send(b"C\n")

    def on_disconnect(self) -> None:
        """Tell that the connection was lost."""
        self.connected = False
        self._send(b"D\n")

    def handle_message(self, topic: str, payload: bytes, *, retained: bool) -> None:
        """Deliver a message."""
        header = f"M {retained:d} {topic} {len(payload)}\n".encode()
        self._send(header + payload)


class FirmwareRunner:
    """Boot the firmware again and again with the same flash storage."""

    def __init__(self, program: Path, folder: Path) -> None:
        """Start with erased flash storage."""
        self._program = program
        self._flash = folder / "flash.bin"
        self._device: FirmwareDevice | None = None

    def boot(
        self,
        _device_id: str,
        hardware: Hardware,
        _flash: object,
        publish: Publish,
        now: float,
        reason: str = "power_on",
    ) -> FirmwareDevice:
        """Cut the power of the running firmware and boot."""
        self.stop()
        number = str(RESET_REASONS[reason])
        command = [str(self._program), str(self._flash), number]
        self._device = FirmwareDevice(command, hardware, publish, now)
        return self._device

    def stop(self) -> None:
        """Cut the power."""
        if self._device:
            process, self._device = self._device.process, None
            process.kill()
            process.communicate()

    def __enter__(self) -> Self:
        """Return the runner."""
        return self

    def __exit__(
        self,
        _type: type[BaseException] | None,
        _error: BaseException | None,
        _traceback: TracebackType | None,
    ) -> None:
        """Stop the firmware."""
        self.stop()
