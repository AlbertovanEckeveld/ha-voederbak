"""Shared test setup."""

# Import this first, or Home Assistant finds the example integrations of the
# test plugin instead of the integration in this repository.
import custom_components.voederbak  # noqa: F401

# isort: split
import fcntl
from pathlib import Path

import pytest

from firmware.test.runner import build


@pytest.fixture(scope="session")
def firmware_program(tmp_path_factory: pytest.TempPathFactory, worker_id: str) -> Path:
    """Compile the firmware once for all workers."""
    folder = tmp_path_factory.getbasetemp()
    if worker_id != "master":
        folder = folder.parent
    with (folder / "firmware.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        program = folder / "firmware"
        if not program.exists():
            result = build(folder)
            if isinstance(result, str):
                pytest.skip(result)
    return program
