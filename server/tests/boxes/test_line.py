"""The line for commands and what one may use up (ADR 0118), with real processes."""

import asyncio
import json
import shutil
import sys
from pathlib import Path

import pytest

from enzo.boxes import limits
from enzo.boxes.line import Line
from enzo.boxes.manager import Boxes
from enzo.brain.models import ToolCall
from enzo.context import StepSays, notice_var, origin_var, turn_var
from enzo.tools.registry import ToolRegistry
from enzo.tools.shell import shell_tools
from tests.boxes.conftest import Run

GB = 1024**3


class Computer:
    """An Enzo folder and its ``run_command``, with a line of the test's own."""

    def __init__(self, home: Path, places: int) -> None:
        self.folder = home / "Enzo"
        self.low = False
        boxes = Boxes(private=(), line=Line(places, low=lambda: self.low))
        self.tools = ToolRegistry(shell_tools(self.folder, boxes=boxes))
        self.said: list[tuple[str, str]] = []

    def start(
        self, name: str, *, job: str | None = None, origin: str = "user", timeout_s: int = 20
    ) -> "asyncio.Task[str]":
        """Runs ``name``, which notes that it began and ends once ``name``.go is there."""
        command = f"echo {name} >> began; until [ -e {name}.go ]; do sleep 0.02; done; echo {name}"

        async def go() -> str:
            turn_var.set(job or name)
            origin_var.set(origin)
            notice_var.set(
                lambda n: (
                    self.said.append((n.call_id, n.label)) if isinstance(n, StepSays) else None
                )
            )
            call = ToolCall(
                id=name,
                name="run_command",
                arguments_json=json.dumps(
                    {"command": command, "folder": ".", "timeout_s": timeout_s}
                ),
            )
            return (await self.tools.execute(call, approved=True)).result.content

        return asyncio.create_task(go())

    def began(self) -> list[str]:
        file = self.folder / "began"
        return file.read_text().split() if file.exists() else []

    async def several(self, count: int) -> None:
        """Waits until ``count`` have begun, and gives another one time to begin wrongly."""
        for _ in range(250):
            if len(self.began()) >= count:
                break
            await asyncio.sleep(0.02)
        await asyncio.sleep(0.3)
        assert len(self.began()) == count

    async def until(self, *names: str) -> None:
        """The same for these, in this order."""
        await self.several(len(names))
        assert self.began() == list(names)

    def end(self, *names: str) -> None:
        for name in names:
            (self.folder / f"{name}.go").touch()

    def waits(self, name: str) -> str:
        return [label for call, label in self.said if call == name][-1]


async def test_no_more_run_at_once_than_there_are_places(home: Path) -> None:
    computer = Computer(home, places=2)
    tasks = [computer.start(n) for n in ("a", "b")]
    await asyncio.sleep(0.2)
    tasks += [computer.start(n) for n in ("c", "d")]
    await computer.several(2)
    assert sorted(computer.began()) == ["a", "b"]
    assert computer.waits("c").endswith("(waits for a free place: number 1 in line)")
    assert computer.waits("d").endswith("(waits for a free place: number 2 in line)")
    computer.end("a", "b", "c", "d")
    assert all('"exit_code":0' in done for done in await asyncio.gather(*tasks))
    assert "waits" not in computer.waits("d")  # its line reads as before once it runs


async def test_the_user_goes_before_background_work(home: Path) -> None:
    computer = Computer(home, places=1)
    tasks = [computer.start("first")]
    await computer.until("first")
    tasks += [computer.start("task", origin="task")]
    await asyncio.sleep(0.1)
    tasks += [computer.start("mine")]
    await asyncio.sleep(0.1)
    computer.end("first")
    await computer.until("first", "mine")
    computer.end("mine", "task")
    await asyncio.gather(*tasks)
    assert computer.began() == ["first", "mine", "task"]


async def test_one_command_of_a_job_at_a_time(home: Path) -> None:
    computer = Computer(home, places=4)
    tasks = [computer.start("a", job="same")]
    await computer.until("a")
    tasks += [computer.start("b", job="same"), computer.start("other")]
    await computer.until("a", "other")
    assert computer.waits("b").endswith("(waits for the command before it)")
    computer.end("a", "b", "other")
    await asyncio.gather(*tasks)


async def test_waiting_takes_nothing_from_its_own_time(home: Path) -> None:
    computer = Computer(home, places=1)
    first = computer.start("first")
    await computer.until("first")
    second = computer.start("second", timeout_s=1)
    await asyncio.sleep(1.5)
    computer.end("first", "second")
    await first
    assert '"exit_code":0' in await second


async def test_stop_leaves_the_line_and_frees_a_place(home: Path) -> None:
    computer = Computer(home, places=1)
    first = computer.start("first")
    await computer.until("first")
    waiting, last = computer.start("waiting"), computer.start("last")
    await asyncio.sleep(0.1)
    waiting.cancel()
    first.cancel()
    await computer.until("first", "last")
    computer.end("last")
    assert '"exit_code":0' in await last


async def test_two_at_once_while_memory_is_low_and_more_when_it_is_back(home: Path) -> None:
    computer = Computer(home, places=4)
    computer.low = True
    tasks = [computer.start(n) for n in ("a", "b", "c")]
    await computer.several(2)
    assert "low on memory: number 1 in line" in computer.waits("c")
    computer.low = False  # nothing ended: it looks again by itself
    await computer.several(3)
    computer.end("a", "b", "c")
    await asyncio.gather(*tasks)


async def test_too_much_memory_stops_it_with_its_reason(
    run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(limits, "most_memory", lambda: GB // 5)
    eats = f"{sys.executable} -c 'import time; b = bytearray(400 << 20); time.sleep(15)'"
    out = await run(f"echo before; {eats}")
    assert out.stopped is not None
    assert "memory" in out.stopped
    assert (out.exit_code, out.output, out.timed_out) == (None, "before\n", False)


async def test_memory_that_programs_share_is_counted_once(
    run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(limits, "most_memory", lambda: GB // 2)
    forks = (
        "import os, time\n"
        "b = bytearray(os.urandom(1 << 20) * 200)\n"
        "[os.fork() or (time.sleep(2.5), os._exit(0)) for _ in range(4)]\n"
        "time.sleep(2.5)"
    )
    out = await run(f'{sys.executable} -c "{forks}" && echo done')
    assert (out.stopped, out.output) == (None, "done\n")


async def test_a_disk_nearly_full_stops_the_command_that_filled_it(
    run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    usage = shutil.disk_usage("/")
    free = iter([3 * GB, 2 * GB, GB // 2])
    monkeypatch.setattr(shutil, "disk_usage", lambda _: usage._replace(free=next(free, GB // 2)))
    out = await run("sleep 15")
    assert out.stopped is not None
    assert "disk" in out.stopped


async def test_a_disk_that_was_full_before_stops_nothing(
    run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    usage = shutil.disk_usage("/")
    monkeypatch.setattr(shutil, "disk_usage", lambda _: usage._replace(free=GB // 2))
    out = await run("sleep 1.5; echo done")
    assert (out.stopped, out.output) == (None, "done\n")


async def test_a_folder_removed_while_a_command_runs_does_not_end_it(run: Run) -> None:
    out = await run('rm -rf "$PWD"; sleep 1.5; echo done', outside_sandbox=True)
    assert (out.stopped, out.exit_code, out.output) == (None, 0, "done\n")
