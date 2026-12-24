"""The computer is held awake only while Enzo works (ADR 0126). Needs no database."""

import asyncio
import subprocess
import sys
from collections.abc import Callable

import pytest

from enzo.awake import Awake

HOLD = (sys.executable, "-c", "import time; time.sleep(60)")


async def _until(what: Callable[[], bool]) -> None:
    async with asyncio.timeout(10):
        while not what():  # noqa: ASYNC110 - a process has no event for this
            await asyncio.sleep(0.01)


def _holds(awake: Awake) -> bool:
    return awake._held is not None and awake._held.returncode is None


async def test_it_is_held_while_enzo_works_and_let_go_after() -> None:
    busy = False
    awake = Awake(lambda: busy, command=HOLD, every_s=0.01)
    awake.start()
    await asyncio.sleep(0.1)
    assert not _holds(awake)
    busy = True
    await _until(lambda: _holds(awake))
    held = awake._held
    assert held is not None
    await asyncio.sleep(0.1)
    assert awake._held is held  # one hold, not one for each look
    busy = False
    await _until(lambda: held.returncode is not None)
    busy = True
    await _until(lambda: _holds(awake))
    last = awake._held
    await awake.stop()  # Enzo closes in the middle of its work
    assert last is not None
    assert last.returncode is not None


async def test_a_missing_command_never_stops_the_work() -> None:
    awake = Awake(lambda: True, command=("/nowhere/caffeinate",), every_s=0.01)
    awake.start()
    await asyncio.sleep(0.1)
    await awake.stop()


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS only")
def test_a_killed_enzo_lets_the_mac_sleep() -> None:
    enzo = subprocess.Popen(HOLD)  # noqa: S603
    hold = ["/usr/bin/caffeinate", "-i", "-w", str(enzo.pid)]
    caffeinate = subprocess.Popen(hold)  # noqa: S603
    try:
        said = ""
        for _ in range(50):
            said = subprocess.run(
                ["/usr/bin/pmset", "-g", "assertions"], check=True, capture_output=True, text=True
            ).stdout
            if f"pid {caffeinate.pid}(caffeinate)" in said:
                break
        assert f"pid {caffeinate.pid}(caffeinate)" in said
        assert "PreventUserIdleSystemSleep" in said
        enzo.kill()
        enzo.wait()
        caffeinate.wait(10)  # it ended by itself
    finally:
        enzo.kill()
        caffeinate.kill()
        caffeinate.wait()
