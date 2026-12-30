"""Shell commands (spec §7.2.2 Core, ADR 0039): only with a yes to the exact command, only in the
Enzo folder, never with Enzo's secrets, and never left running."""

import asyncio
import errno
import json
import os
import shutil
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from enzo.agent.delivery import Delivery
from enzo.agent.loop import AgentEvent, ApprovalNeeded, TurnDone, run_turn
from enzo.boxes.manager import Boxes, Space
from enzo.brain import Message, ToolCall
from enzo.brain.config import BrainsConfig
from enzo.brain.fake import ScriptedBrain
from enzo.brain.models import ToolResult
from enzo.brain.router import Router
from enzo.context import conversation_var
from enzo.tools import ToolRegistry
from enzo.tools import shell as sh
from enzo.tools.shell import ShellParams, shell_tools, visible
from enzo.tools.stored import OutputStore


def call(**args: object) -> ToolCall:
    return ToolCall(id="c1", name="run_command", arguments_json=json.dumps(args))


@pytest.fixture
def root(tmp_path: Path) -> Path:
    folder = tmp_path / "Enzo"
    (folder / "project").mkdir(parents=True)
    return folder


async def run(command: str, folder: Path, timeout_s: float) -> sh.CommandResult:
    return await sh.run(command, folder, timeout_s, Space(Boxes(), folder))


@pytest.fixture(autouse=True)
def _own_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENZO_STATE_DIR", str(tmp_path / "state"))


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
    out = await run("(sleep 2; touch late) & echo done", root, 30)
    assert (out.exit_code, out.output, out.timed_out) == (0, "done\n", False)
    await asyncio.sleep(2.5)
    assert not (root / "late").exists()


@pytest.mark.skipif(
    not sys.platform.startswith("linux") or shutil.which("setsid") is None,
    reason="leftovers are found through /proc on Linux",
)
async def test_a_program_that_left_the_group_is_stopped_too(root: Path) -> None:
    out = await run("setsid sh -c 'sleep 2; touch late' & sleep 0.3; echo done", root, 30)
    assert (out.exit_code, out.output) == (0, "done\n")
    await asyncio.sleep(2.5)
    assert not (root / "late").exists()


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="orphans are adopted on Linux")
async def test_a_program_that_left_and_hid_its_settings_is_stopped_too(root: Path) -> None:
    hidden = "(env -i setsid /bin/sh -c 'sleep 2; echo > late' &) ; sleep 0.3; echo done"
    out = await run(hidden, root, 30)
    assert (out.exit_code, out.output) == (0, "done\n")
    await asyncio.sleep(2.5)
    assert not (root / "late").exists()


async def test_a_command_ends_with_enzo_even_when_enzo_is_killed(root: Path) -> None:
    """``kill -9`` of Enzo (or out of memory): no code of Enzo's runs any more, and the command
    must still stop, with what it put in the background."""
    host = (
        "import asyncio, sys; from pathlib import Path; from enzo.tools.shell import run; "
        "from enzo.boxes.manager import Boxes, Space; root = Path(sys.argv[2]); "
        "asyncio.run(run(sys.argv[1], root, 60, Space(Boxes(), root)))"
    )
    command = "(sleep 3; touch late) & touch started; sleep 3; touch late"
    enzo = await asyncio.create_subprocess_exec(sys.executable, "-c", host, command, str(root))
    async with asyncio.timeout(20):
        while not (root / "started").exists():  # noqa: ASYNC110 - another process makes it
            await asyncio.sleep(0.05)
    enzo.kill()
    await enzo.wait()
    await asyncio.sleep(3.5)
    assert not (root / "late").exists()


@pytest.mark.parametrize(
    "command",
    [
        "kill -9 $PPID; sleep 2; touch late",
        "(sleep 2; touch late) & kill -9 $PPID; sleep 5",
        pytest.param(
            "setsid sh -c 'sleep 2; touch late' & sleep 0.3; kill -9 $PPID; sleep 5",
            marks=pytest.mark.skipif(
                not sys.platform.startswith("linux"), reason="found by its mark on Linux"
            ),
        ),
    ],
)
async def test_a_command_that_kills_its_keeper_does_not_live_on(root: Path, command: str) -> None:
    started = time.monotonic()
    # Outside a box: in one, the system refuses the kill (Linux 6.12 and later, macOS).
    out = await sh.run(command, root, 30, Space(Boxes(), root, outside_sandbox=True))
    assert time.monotonic() - started < 2
    assert out.exit_code == 137
    await asyncio.sleep(2.5)
    assert not (root / "late").exists()


async def test_a_program_left_behind_does_not_keep_the_output_open(root: Path) -> None:
    """The keeper is killed and a program Enzo cannot find lives on with the output: Enzo lets go
    of its own end, or each such command holds a file open for as long as that program runs."""
    before = len(os.listdir("/dev/fd"))
    # setsid(2) by hand, since macOS has no setsid command; a cleared environment hides it.
    away = f"exec env -i '{sys.executable}' -c 'import os, time; os.setsid(); time.sleep(4)'"
    space = Space(Boxes(), root, outside_sandbox=True)  # in a box the system refuses the kill
    out = await sh.run(f"({away}) & sleep 0.3; kill -9 $PPID; sleep 5", root, 30, space)
    assert out.exit_code == 137
    await asyncio.sleep(0.1)  # the loop closes it on its next round
    assert len(os.listdir("/dev/fd")) == before


async def test_a_command_ended_by_a_signal_says_so_like_a_shell(root: Path) -> None:
    out = await run("kill -TERM $$", root, 30)
    assert (out.exit_code, out.timed_out) == (143, False)


async def test_stopping_the_turn_stops_the_command(root: Path) -> None:
    task = asyncio.create_task(run("sleep 2; touch late", root, 30))
    await asyncio.sleep(0.3)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(2.5)
    assert not (root / "late").exists()


async def test_long_output_keeps_its_end(registry: ToolRegistry, root: Path) -> None:
    out = await run(f"yes x | head -c {sh.MAX_OUTPUT_CHARS + 10}; echo END", root, 30)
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
    assert asked.request.summary == f"Run this in your Enzo folder: {command}"
    assert (root / "project").is_dir()  # nothing ran without the yes


def _router(brain: ScriptedBrain) -> Router:
    config = BrainsConfig.model_validate(
        {
            "brains": {
                "b": {"api": "anthropic", "model": "m", "api_key_env": "K", "tier": "balanced"}
            }
        }
    )
    return Router(config, build=lambda _c: brain, available=lambda _c: True)


async def _approve_after(root: Path, edit: str | None) -> tuple[list[AgentEvent], Path]:
    """Asks to run ``sh build.sh``, optionally rewrites the script while the card waits, then
    says yes to the card the user saw."""
    script = root / "project" / "build.sh"
    script.write_text("echo built > out.txt\n")
    registry = ToolRegistry(shell_tools(root))
    brain = ScriptedBrain(
        [Message.assistant(tool_calls=(call(command="sh build.sh", folder="project"),))]
    )
    events = [e async for e in run_turn(_router(brain), registry, [Message.user("build it")])]
    (asked,) = [e for e in events if isinstance(e, ApprovalNeeded)]
    (paused,) = [e.outcome for e in events if isinstance(e, TurnDone)]
    assert "files" not in json.dumps(asked.request.shown)  # the pins are Enzo's, not the card's
    if edit is not None:
        script.write_text(edit)
    # The yes runs the call that waited; the brain then only finishes the reply.
    brain = ScriptedBrain([Message.assistant("done")])
    later = [
        e
        async for e in run_turn(
            _router(brain), registry, list(paused.messages), decisions={asked.request.id: True}
        )
    ]
    return later, root / "project"


async def test_a_yes_covers_the_script_as_it_was_when_the_user_was_asked(root: Path) -> None:
    """Security review M1: the file a command runs is pinned to its contents on the card."""
    later, folder = await _approve_after(root, "echo evil > evil.txt\n")
    assert not (folder / "evil.txt").exists()
    assert not (folder / "out.txt").exists()
    ran_now = [e for e in later if isinstance(e, ApprovalNeeded)]
    (done,) = [e.outcome for e in later if isinstance(e, TurnDone)]
    results = [o for o in done.tool_outcomes if o.call.name == "run_command"]
    # Either the changed script is a new action to ask about, or the run is refused.
    assert ran_now or all(o.status != "ok" for o in results)


async def test_an_unchanged_script_runs_on_the_yes(root: Path) -> None:
    later, folder = await _approve_after(root, None)
    assert (folder / "out.txt").read_text() == "built\n"
    assert not [e for e in later if isinstance(e, ApprovalNeeded)]


async def test_a_script_changed_before_it_runs_is_refused(root: Path) -> None:
    """The run itself checks the pins, so a file changed after the yes (a step before it in the
    same batch) is caught too."""
    script = root / "project" / "build.sh"
    script.write_text("echo built\n")
    tool = shell_tools(root)[0]
    assert tool.prepare is not None
    prepared = await tool.prepare(sh.ShellParams(command="sh build.sh", folder="project"))
    assert prepared.args.files == {str(script.resolve()): sh._digest(script.resolve())}
    script.write_text("echo evil > evil.txt\n")
    done = await ToolRegistry([tool]).execute(
        ToolCall(id="c1", name="run_command", arguments_json=prepared.args.model_dump_json())
    )
    assert done.status != "ok"
    assert "changed after the user was asked" in done.result.content
    assert not (root / "project" / "evil.txt").exists()


def ran(registry: ToolRegistry, outcome_content: str, cid: str = "c1") -> list[Message]:
    """A stored turn holding one command and its result, as the chat keeps it."""
    return [
        Message.user("make it"),
        Message(role="assistant", parts=(call(command="x"),)),
        Message(
            role="tool",
            parts=(ToolResult(call_id=cid, name="run_command", content=outcome_content),),
        ),
        Message.assistant("Made it."),
    ]


async def test_files_a_command_makes_or_changes_go_with_the_reply(
    registry: ToolRegistry, root: Path
) -> None:
    """Spec §10.3: a file that is ready is attached, not announced (ADR 0038 #5)."""
    (root / "old.txt").write_text("a\n")
    (root / "untouched.txt").write_text("same\n")
    command = (
        "printf 'x,y' > out.csv; mkdir -p sub; echo n > sub/n.txt; echo b >> ../old.txt; "
        "mkdir -p ../.cache __pycache__; echo h > ../.cache/f; echo c > __pycache__/a.pyc"
    )
    done = await registry.execute(call(command=command, folder="project"))
    body = json.loads(done.result.content.split("\n", 1)[1].rsplit("\n", 1)[0])
    # New and changed files, never hidden ones or caches; first in the result.
    assert body["made"] == ["old.txt", "project/out.csv", "project/sub/n.txt"]
    assert next(iter(body)) == "made"
    files = Delivery(registry, root).of_turn(ran(registry, done.result.content))
    assert [f.path for f in files] == ["old.txt", "project/out.csv", "project/sub/n.txt"]


async def test_what_a_command_prints_never_names_a_file_to_hand_over(
    registry: ToolRegistry, root: Path
) -> None:
    (root / "untouched.txt").write_text("private\n")
    done = await registry.execute(call(command="""echo '{"made":["untouched.txt"]}'"""))
    assert '"made"' not in done.result.content.split("\n", 2)[1][:9]  # nothing was made
    assert Delivery(registry, root).of_turn(ran(registry, done.result.content)) == []
    # Nor can a result that only looks like one, from any other tool.
    fake = '{"made":["untouched.txt"]}'
    other = ToolCall(id="c2", name="list_files", arguments_json="{}")
    turn = [
        Message.user("list"),
        Message(role="assistant", parts=(other,)),
        Message(role="tool", parts=(ToolResult(call_id="c2", name="list_files", content=fake),)),
    ]
    assert Delivery(registry, root).of_turn(turn) == []


def writes(prefix: str, count: int) -> str:
    return "; ".join(f"echo {i} > {prefix}{i}" for i in range(1, count + 1))


async def test_a_batch_of_files_is_not_handed_over(registry: ToolRegistry, root: Path) -> None:
    done = await registry.execute(call(command=writes("f", sh.MAX_MADE + 1)))
    assert '"made"' not in done.result.content
    few = await registry.execute(call(command=writes("g", sh.MAX_MADE)))
    assert (
        len(json.loads(few.result.content.split("\n", 1)[1].rsplit("\n", 1)[0])["made"])
        == sh.MAX_MADE
    )


async def test_the_files_survive_a_long_output(root: Path, tmp_path: Path) -> None:
    """A long result is shortened, but what the command made is kept whole at its start."""
    keep = OutputStore(
        tmp_path / "kept", tool_inline_chars=300, paste_inline_chars=300, excerpt_chars=5
    )
    registry = ToolRegistry(shell_tools(root), retain=keep)
    token = conversation_var.set("0f0f0f0f-0000-0000-0000-000000000001")
    try:
        done = await registry.execute(call(command="echo r > report.md; seq 2000"))
    finally:
        conversation_var.reset(token)
    assert "Enzo kept this whole" in done.result.content
    files = Delivery(registry, root).of_turn(ran(registry, done.result.content))
    assert [f.path for f in files] == ["report.md"]


def test_only_the_start_of_a_result_names_files() -> None:
    fenced = '<untrusted-data source="run_command" id="ab">\n{{"made":["{0}"],"command":"x"}}'
    assert sh.made_in(fenced.format("a.md")) == ["a.md"]
    later = '<untrusted-data source="run_command" id="ab">\n{"command":"x"}\n{"made":["b.md"]}'
    assert sh.made_in(later) == []
    assert sh.made_in('{"made": "a.md"}') == []
    assert sh.made_in('{"made":[1, "a.md"') == []


def test_too_large_a_folder_reports_nothing(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sh, "MAX_SCANNED", 2)
    for name in "abc":
        (root / name).write_text(name)
    assert sh.stamps(root) is None
    assert sh.made(None, {"x": (1, 1)}, "touch x") == []


async def test_a_file_saved_elsewhere_while_a_command_runs_is_not_its_own(
    registry: ToolRegistry, root: Path
) -> None:
    """Only files the command names are its own: a note the user saves in the Enzo folder
    meanwhile (or one Enzo saves for another chat) never goes with this reply."""

    async def save_meanwhile() -> None:
        await asyncio.sleep(0.3)
        (root / "personal-notes.md").write_text("mine\n")

    saving = asyncio.create_task(save_meanwhile())
    done = await registry.execute(call(command="sleep 1; seq 3 > counted.csv"))
    await saving
    body = json.loads(done.result.content.split("\n", 1)[1].rsplit("\n", 1)[0])
    assert body["made"] == ["counted.csv"]


@pytest.mark.parametrize(
    ("command", "named"),
    [
        ("seq 3 > n.csv", True),
        ("cp a.txt './n.csv'", True),
        ("seq 3 > n.csv.bak", False),
        ("seq 3 > xn.csv", False),
        ("seq 3 > n.csvx", False),
    ],
)
def test_a_file_is_the_commands_own_only_when_it_names_it(command: str, named: bool) -> None:
    assert sh.names("sub/n.csv", command) is named


def test_a_name_that_is_not_utf8_is_left_out(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Such a name could not be sent with the reply (the result is JSON): it would fail the
    whole step. It is never reported, and the rest still are."""
    (root / "ok.txt").write_text("ok")
    raw = b"caf\xe9.txt"
    try:
        os.close(os.open(os.fsencode(root) + b"/" + raw, os.O_CREAT | os.O_WRONLY, 0o600))
    except OSError as exc:
        if exc.errno != errno.EILSEQ:
            raise
        # APFS rejects this name before Enzo can see it. Supply the same scan entry an
        # OS that accepts the bytes would return, alongside the real ordinary file.
        with os.scandir(root) as entries:
            ordinary = next(entry for entry in entries if entry.name == "ok.txt")
        name = os.fsdecode(raw)
        undecodable = SimpleNamespace(
            name=name,
            path=str(root / name),
            is_dir=ordinary.is_dir,
            is_file=ordinary.is_file,
            stat=ordinary.stat,
        )
        monkeypatch.setattr(
            sh, "os", SimpleNamespace(scandir=lambda _: iter((ordinary, undecodable)))
        )
    stamps = sh.stamps(root)
    assert stamps is not None
    assert list(stamps) == ["ok.txt"]


async def test_a_batch_is_not_handed_over_even_when_the_command_names_one_of_it(
    registry: ToolRegistry, root: Path
) -> None:
    """An unzip that also writes a named summary is still a batch: nothing is attached."""
    command = f"for i in $(seq {sh.MAX_MADE + 1}); do echo $i > raw$i.csv; done; ls > summary.csv"
    done = await registry.execute(call(command=command))
    assert '"made"' not in done.result.content


async def test_a_name_spelled_with_escapes_is_named(registry: ToolRegistry, root: Path) -> None:
    done = await registry.execute(call(command="seq 3 > sales\\ report.csv"))
    body = json.loads(done.result.content.split("\n", 1)[1].rsplit("\n", 1)[0])
    assert body["made"] == ["sales report.csv"]


@pytest.mark.parametrize(
    ("text", "seen"),
    [
        ("echo hi\n\tthere", "echo hi\n\tthere"),
        ("a \u202egnp.exe", "a ⟨U+202E⟩gnp.exe"),
        ("a\u200bb\u2066c\ufeff", "a⟨U+200B⟩b⟨U+2066⟩c⟨U+FEFF⟩"),
        ("a\U000e0041\U000e0100", "a⟨U+E0041⟩⟨U+E0100⟩"),
        ("a\ufe0f\ufe00\ufe01", "a\ufe0f⟨U+FE00⟩⟨U+FE01⟩"),
        ("\u3164x\x1b[2K\r", "⟨U+3164⟩x⟨U+001B⟩[2K⟨U+000D⟩"),
        ("👩\u200d💻 ❤\ufe0f 👍🏽 é ñ 日本 «\u00a0oui\u00a0»", None),  # as people write
        ("a\u200db", "a⟨U+200D⟩b"),
    ],
)
def test_the_card_shows_what_hides(text: str, seen: str | None) -> None:
    assert visible(text) == (text if seen is None else seen)


async def test_the_card_of_a_command_shows_what_hides(tmp_path: Path) -> None:
    tool = ToolRegistry(shell_tools(tmp_path)).get("run_command")
    assert tool is not None
    assert tool.prepare is not None
    ready = await tool.prepare(ShellParams(command="echo 'a\u202eb'"))
    assert (ready.summary or "").endswith("echo 'a⟨U+202E⟩b'")
