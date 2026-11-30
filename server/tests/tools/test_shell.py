"""Shell commands (spec §7.2.2 Core, ADR 0039): only with a yes to the exact command, only in the
Enzo folder, never with Enzo's secrets, and never left running."""

import asyncio
import json
import time
from pathlib import Path

import pytest

from enzo.agent.loop import ApprovalNeeded, run_turn
from enzo.brain import Message, ToolCall
from enzo.brain.config import BrainsConfig
from enzo.brain.fake import ScriptedBrain
from enzo.brain.router import Router
from enzo.tools import ToolRegistry
from enzo.tools import shell as sh
from enzo.tools.shell import shell_tools


def call(**args: object) -> ToolCall:
    return ToolCall(id="c1", name="run_command", arguments_json=json.dumps(args))


@pytest.fixture
def root(tmp_path: Path) -> Path:
    folder = tmp_path / "Enzo"
    (folder / "project").mkdir(parents=True)
    return folder


@pytest.fixture
def registry(root: Path) -> ToolRegistry:
    return ToolRegistry(shell_tools(root))


async def test_it_runs_in_the_enzo_folder_and_says_what_happened(
    registry: ToolRegistry, root: Path
) -> None:
    done = await registry.execute(call(command="pwd; echo oops >&2; exit 3", folder="project"))
    assert done.status == "ok"
    # What a command prints is outside data (§12.4).
    assert done.result.content.startswith('<untrusted-data source="run_command"')
    body = json.loads(done.result.content.split("\n", 1)[1].rsplit("\n", 1)[0])
    assert body["exit_code"] == 3
    assert body["output"] == f"{(root / 'project').resolve()}\noops\n"
    assert not body["timed_out"]


@pytest.mark.parametrize("folder", ["..", "/etc", ".enzo", "missing"])
async def test_it_never_runs_outside_the_enzo_folder(
    registry: ToolRegistry, root: Path, folder: str
) -> None:
    (root / ".enzo").mkdir(exist_ok=True)
    done = await registry.execute(call(command="touch ran", folder=folder))
    assert done.status == "failed"
    assert not list(root.parent.rglob("ran"))


async def test_enzo_secrets_never_reach_a_command(
    registry: ToolRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ENZO_VAULT_KEY", "vault-secret-value")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "key-secret-value")
    monkeypatch.setenv("LANG", "C.UTF-8")
    done = await registry.execute(call(command="env"))
    assert "secret-value" not in done.result.content
    assert "LANG=C.UTF-8" in done.result.content
    assert "PATH=" in done.result.content


async def test_a_command_that_runs_too_long_is_stopped_whole(
    registry: ToolRegistry, root: Path
) -> None:
    started = time.monotonic()
    # A child in the background would outlive a plain kill of the shell.
    done = await registry.execute(
        call(command="(sleep 3; touch late) & echo started; sleep 30", timeout_s=1)
    )
    assert time.monotonic() - started < 10
    body = json.loads(done.result.content.split("\n", 1)[1].rsplit("\n", 1)[0])
    assert (body["timed_out"], body["exit_code"], body["output"]) == (True, None, "started\n")
    await asyncio.sleep(3.5)
    assert not (root / "late").exists()


async def test_nothing_it_started_keeps_running_after_it_ends(root: Path) -> None:
    out = await sh.run("(sleep 2; touch late) & echo done", root, 30)
    assert (out.exit_code, out.output, out.timed_out) == (0, "done\n", False)
    await asyncio.sleep(2.5)
    assert not (root / "late").exists()


async def test_stopping_the_turn_stops_the_command(root: Path) -> None:
    task = asyncio.create_task(sh.run("sleep 2; touch late", root, 30))
    await asyncio.sleep(0.3)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(2.5)
    assert not (root / "late").exists()


async def test_long_output_keeps_its_end(registry: ToolRegistry, root: Path) -> None:
    out = await sh.run(f"yes x | head -c {sh.MAX_OUTPUT_CHARS + 10}; echo END", root, 30)
    assert out.truncated
    assert out.output.endswith("END\n")
    assert len(out.output) == sh.MAX_OUTPUT_CHARS


async def test_it_waits_for_a_yes_to_the_exact_command(root: Path) -> None:
    command = "rm -rf project"
    brain = ScriptedBrain([Message.assistant(tool_calls=(call(command=command),))])
    config = BrainsConfig.model_validate(
        {
            "brains": {
                "b": {"api": "anthropic", "model": "m", "api_key_env": "K", "tier": "balanced"}
            }
        }
    )
    router = Router(config, build=lambda _c: brain, available=lambda _c: True)
    history = [Message.user("clean up")]
    events = [e async for e in run_turn(router, ToolRegistry(shell_tools(root)), history)]
    (asked,) = [e for e in events if isinstance(e, ApprovalNeeded)]
    assert asked.request.summary == f"Run this command in your Enzo folder: {command}"
    assert (root / "project").is_dir()  # nothing ran without the yes
