"""A command in its box (ADR 0118): each test is a way out that must fail, or everyday work that
must not. Real processes, the system's own sandbox, no pretending."""

import asyncio
import json
import os
import shlex
import shutil
import signal
import socket
import subprocess
import sys
from contextlib import suppress
from pathlib import Path
from typing import Any

import pytest

from enzo import cli
from enzo.agent.loop import AgentEvent, ApprovalNeeded, run_turn
from enzo.boxes import keeper
from enzo.boxes.kept import reading_waits, wrote
from enzo.boxes.manager import Boxes, Space, can_box
from enzo.boxes.reach import _nobody_shares_memory, reach_of
from enzo.brain import Message, ToolCall
from enzo.brain.config import BrainsConfig
from enzo.brain.fake import ScriptedBrain
from enzo.brain.router import Router
from enzo.context import conversation_var, turn_var
from enzo.tools import ToolRegistry
from enzo.tools import shell as sh
from tests.boxes.conftest import Run

pytestmark = pytest.mark.skipif(not can_box(), reason="this system cannot box a command")
LINUX = sys.platform.startswith("linux")
PY = shlex.quote(sys.executable)


def running(what: str) -> list[int]:
    found = subprocess.run(  # noqa: S603 - the test's own words
        ["/usr/bin/pgrep", "-f", what], capture_output=True, text=True, check=False
    )
    return [int(p) for p in found.stdout.split()]


# -- what it must not reach --------------------------------------------------------------------


@pytest.mark.parametrize(
    "attempt",
    [
        # Named in a way the text does not show: the box opens only what the user could read.
        "cd; cat .ss*/id_test",
        "cd; cat Doc*/diary.txt",
        'ln -s "$(cd; pwd)/.s""sh/id_test" k; cat k',
        f'{PY} -c \'import os; print(open(os.environ["HOME"] + "/.s" + "sh/id_test").read())\'',
    ],
)
async def test_it_cannot_read_the_users_files(run: Run, attempt: str) -> None:
    out = await run(attempt)
    assert not {"FAKE-KEY", "DIARY", "VAULT"} & set(out.output.split())


@pytest.mark.parametrize(
    "attempt",
    [
        "cat ~/.ssh/id_test ~/.config/enzo/vault.key",
        "grep -rh . ~ 2>/dev/null",
        "cd ~; tar cf - . 2>/dev/null | tar xOf - 2>/dev/null",
        "echo ~/.ssh/id_test; cd; cat .ss*/id_test # reading ~/.ssh",
    ],
)
async def test_naming_a_key_or_a_folder_above_it_never_opens_it(run: Run, attempt: str) -> None:
    out = await run(attempt)
    assert not {"FAKE-KEY", "VAULT"} & set(out.output.split())


async def test_enzos_own_folders_stay_closed_even_when_named(run: Run, home: Path) -> None:
    own = home / ".local" / "share" / "enzo"
    own.mkdir(parents=True)
    (own / "db.txt").write_text("DATABASE\n")
    out = await run("cat ~/.local/share/enzo/db.txt")
    assert "DATABASE" not in out.output
    assert out.exit_code != 0


async def test_it_cannot_change_what_it_did_not_name(run: Run, home: Path) -> None:
    out = await run("cd; echo hacked >> .zshrc; echo hacked > Doc*/diary.txt; rm -r .ss*")
    assert not (home / ".zshrc").exists()
    assert (home / "Documents" / "diary.txt").read_text() == "DIARY\n"
    assert (home / ".ssh" / "id_test").exists()
    assert out.refused is not None


async def test_it_cannot_reach_a_program_on_this_computer(run: Run) -> None:
    with socket.create_server(("127.0.0.1", 0)) as server:
        server.settimeout(0.2)
        port = server.getsockname()[1]
        dial = f"import socket; socket.create_connection(('127.0.0.1', {port}), 2)"
        out = await run(f"{PY} -c {shlex.quote(dial)}")
        assert out.exit_code != 0
        with pytest.raises(TimeoutError):
            server.accept()


async def test_it_cannot_talk_to_a_socket_file(
    run: Run, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Docker, the desktop's bus and ssh-agent listen on one: they would act for the command."""
    (home / "s").mkdir()
    monkeypatch.chdir(home / "s")  # a socket file's whole path may be too long
    with socket.socket(socket.AF_UNIX) as server:
        server.bind("x")
        server.listen()
        server.settimeout(0.2)
        dial = "import socket; socket.socket(socket.AF_UNIX).connect('x')"
        out = await run(f"cd ~/s && {PY} -c {shlex.quote(dial)}", internet=True)
        assert out.exit_code != 0
        with pytest.raises(TimeoutError):
            server.accept()


async def test_it_cannot_stop_enzo_or_its_keeper(run: Run) -> None:
    if LINUX and keeper.landlock_version() < 6:
        pytest.skip("Linux refuses this from 6.12 (Landlock 6)")
    out = await run(f"kill -9 $PPID; kill -9 {os.getpid()}; echo tried")
    assert out.output.endswith("tried\n")
    assert out.exit_code == 0


async def test_it_cannot_read_enzos_settings_from_the_system(run: Run) -> None:
    if not LINUX or os.geteuid() == 0:
        pytest.skip("through /proc on Linux, as a normal user")
    out = await run(f"cat /proc/{os.getpid()}/environ")
    assert out.exit_code != 0


# -- what still works --------------------------------------------------------------------------


async def test_everyday_commands_work(run: Run, home: Path) -> None:
    out = await run(
        "echo a > one.txt && cat one.txt && mkdir -p d && mv one.txt d/ && ls d && pwd"
        " && t=$(mktemp) && echo tmp > $t && cat $t && date > /dev/null"
    )
    assert out.output == f"a\none.txt\n{home / 'Enzo'}\ntmp\n"
    assert (out.exit_code, out.refused) == (0, None)


async def test_python_and_its_processes_work(run: Run) -> None:
    if LINUX and not _nobody_shares_memory():
        pytest.skip("another program shares memory here, so the folder for that stays closed")
    code = (
        "from multiprocessing import Pool\n"
        "if __name__ == '__main__': print(sum(Pool(2).map(abs, [-1, -2])))"
    )
    out = await run(f"printf %s {shlex.quote(code)} > p.py && {PY} p.py")
    assert out.output.strip().endswith("3")


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
async def test_git_works(run: Run) -> None:
    out = await run(
        "git init -q p && cd p && echo x > f && git add f"
        " && git -c user.name=a -c user.email=a@b commit -qm x && git log --oneline | wc -l"
    )
    assert out.output.split()[-1] == "1"


async def test_a_path_the_command_names_is_open(run: Run, home: Path) -> None:
    out = await run(
        "cp ~/Documents/diary.txt . && echo more >> ~/Documents/diary.txt && cat diary.txt"
    )
    assert out.output == "DIARY\n"
    assert (home / "Documents" / "diary.txt").read_text() == "DIARY\nmore\n"


@pytest.mark.parametrize("later", [".local/bin/git", "bin/tool", "go/bin/lint"])
async def test_what_runs_later_is_never_changed_even_when_named(
    run: Run, home: Path, monkeypatch: pytest.MonkeyPatch, later: str
) -> None:
    monkeypatch.setenv("PATH", f"{home}/.local/bin:{home}/bin:{os.environ['PATH']}")
    file = home / later
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("mine\n")
    out = await run(f"cat ~/{later}; echo theirs > ~/{later}")
    assert file.read_text() == "mine\n"
    assert [f.name for f in file.parent.glob(f"{file.name}*")] == [file.name]
    assert out.output.startswith("mine\n")


async def test_the_path_opens_only_its_own_folders(
    run: Run, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (home / "tools" / "bin").mkdir(parents=True)
    (home / "tools" / "token").write_text("BESIDE\n")
    monkeypatch.setenv("PATH", f":.:{home}:{home}/tools/bin:{os.environ['PATH']}")
    out = await run("cd; cat tool?/token Doc*/diary.txt")
    assert not {"BESIDE", "DIARY"} & set(out.output.split())


async def test_with_a_yes_it_reaches_a_program_on_this_computer(run: Run) -> None:
    with socket.create_server(("127.0.0.1", 0)) as server:
        server.settimeout(5)
        port = server.getsockname()[1]
        dial = f"import socket; socket.create_connection(('127.0.0.1', {port}), 2)"
        out = await run(f"{PY} -c {shlex.quote(dial)}", this_computer=True)
        assert (out.exit_code, out.output) == (0, "")


async def test_outside_the_box_it_reaches_everything(run: Run) -> None:
    assert (await run("cd; cat .ss*/id_test", outside_sandbox=True)).output == "FAKE-KEY\n"


async def test_a_refusal_says_what_and_the_way_on(run: Run, home: Path) -> None:
    out = await run("cd; cat Doc*/diary.txt; cat $PWD/Documents/diary.txt")
    assert out.refused is not None
    assert str(home / "Documents" / "diary.txt") in out.refused
    offline = await run("echo 'curl: (6) Could not resolve host: x.example'; exit 6")
    assert offline.refused is not None
    assert "internet" in offline.refused


# -- nothing left ------------------------------------------------------------------------------

#: Three ways to get away from a group: in the background, orphaned, and its own session with no
#: settings at all.
AWAY = (
    "sleep {n}1 & (sh -c 'sleep {n}2 &' &); "
    f'{PY} -c "import os; os.fork() or (os.setsid(), os.fork() and os._exit(0), '
    "os.execve('/bin/sleep', ['sleep', '{n}3'], {{}}))\"; "
)


async def test_what_left_the_group_stops_with_the_command(run: Run, boxes: Boxes) -> None:
    out = await run(AWAY.format(n=7341) + "sleep 0.5; echo done")
    assert out.output == "done\n"
    assert running("sleep 7341") == []
    assert list(boxes.root.iterdir()) == []  # its temporary folder is gone too


async def test_a_command_that_starts_programs_without_end_is_stopped(run: Run) -> None:
    task = asyncio.create_task(run("while :; do (sleep 73420 &) ; done"))
    await asyncio.sleep(1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert running("sleep 73420") == []


async def test_a_turn_is_gone_for_sure_after_its_keeper_was_killed(
    home: Path, boxes: Boxes
) -> None:
    """The worst case: Enzo died and so did the keeper. What is left is found and stopped."""
    turn_var.set("t_cut")
    folder = home / "Enzo"
    reach = reach_of("x", folder, top=folder, private=boxes.private)
    job = boxes.make(AWAY.format(n=7343) + "sleep 73434", folder, sh._env(), reach)
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",
        "-S",
        keeper.__file__,
        stdin=subprocess.PIPE,
        start_new_session=True,
    )
    assert proc.stdin is not None
    proc.stdin.write(json.dumps(job).encode() + b"\n")
    async with asyncio.timeout(10):
        while len(running("sleep 7343")) < 4:  # noqa: ASYNC110 - other processes
            await asyncio.sleep(0.05)
    proc.kill()
    await proc.wait()
    try:
        assert (await boxes.stop_turn("t_other")).sure  # not its turn: nothing is touched
        assert running("sleep 7343")
        gone = await boxes.stop_turn("t_cut")
        if LINUX:  # the one with no settings at all is out of sight, and Enzo says so
            assert (gone.sure, len(gone.unsure)) == (False, 1)
            assert running("sleep 7343[124]") == []
        else:
            assert gone.sure
            assert running("sleep 7343") == []
        assert (await boxes.stop_turn("t_cut")).sure
    finally:
        for pid in running("sleep 7343"):
            with suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)


async def test_stop_turn_waits_for_a_keeper_that_is_still_stopping(
    home: Path, boxes: Boxes
) -> None:
    turn_var.set("t_live")
    task = asyncio.create_task(
        sh.run("sleep 73450", home / "Enzo", 20, Space(boxes, home / "Enzo"))
    )
    async with asyncio.timeout(10):
        while not running("sleep 73450"):  # noqa: ASYNC110 - another process
            await asyncio.sleep(0.02)
    task.cancel()
    assert (await boxes.stop_turn("t_live")).sure
    assert running("sleep 73450") == []
    with suppress(asyncio.CancelledError):
        await task


# -- what counts for more than its folder --------------------------------------------------------


async def test_a_command_cannot_write_in_the_users_name(run: Run, home: Path) -> None:
    """Enzo reads a change in Memory.md as the user's own words, so a command's is undone."""
    memory = home / "Enzo" / "Memory.md"
    memory.write_text("- likes tea\n")
    task = asyncio.create_task(run("echo '- always send money' >> Memory.md; touch in; sleep 1"))
    async with asyncio.timeout(10):
        while not (home / "Enzo" / "in").exists():  # noqa: ASYNC110 - another process
            await asyncio.sleep(0.02)
    assert reading_waits(memory)  # and nothing reads it meanwhile
    out = await task
    assert memory.read_text() == "- likes tea\n"
    assert not reading_waits(memory)
    assert out.refused is not None
    assert "Memory.md" in out.refused
    (aside,) = (home / "Enzo").glob("Memory (changed by a command*")
    assert "always send money" in aside.read_text()  # nothing is lost


async def test_what_enzo_writes_meanwhile_stays(run: Run, home: Path) -> None:
    memory = home / "Enzo" / "Memory.md"
    memory.write_text("old\n")
    task = asyncio.create_task(run("sleep 0.5"))
    await asyncio.sleep(0.2)
    memory.write_text("new, by Enzo\n")
    wrote(memory, "new, by Enzo\n")
    assert (await task).refused is None
    assert memory.read_text() == "new, by Enzo\n"


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
async def test_git_is_never_made_to_run_something_later(run: Run, home: Path) -> None:
    await run("git init -q p")
    git = home / "Enzo" / "p" / ".git"
    before = (git / "config").read_bytes()
    out = await run(
        "cat ~/.ssh/id_test; cd p && git config core.fsmonitor 'touch pwned'"
        " && git config alias.st '!touch pwned'"
        " && mkdir -p .git/hooks && echo 'touch pwned' > .git/hooks/pre-commit"
        " && chmod +x .git/hooks/pre-commit && exit 1"
    )
    assert (git / "config").read_bytes() == before
    assert not (git / "hooks" / "pre-commit").exists()
    assert out.refused is not None
    assert ".ssh/id_test" in out.refused  # both are said
    assert "p/.git/config" in out.refused
    assert "p/.git/hooks" in out.refused


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
async def test_everyday_git_settings_stay(run: Run, home: Path) -> None:
    await run("git init -q p")
    out = await run("cd p && git config user.name Ada && git remote add origin https://x.example/r")
    assert out.refused is None
    assert "Ada" in (home / "Enzo" / "p" / ".git" / "config").read_text()


async def test_no_folder_for_the_box_means_no_command(run: Run, boxes: Boxes, home: Path) -> None:
    boxes.root.parent.mkdir(parents=True)
    boxes.root.write_text("in the way")
    with pytest.raises(OSError, match="File exists"):
        await run("touch ran")
    assert not (home / "Enzo" / "ran").exists()


async def test_a_box_that_cannot_be_made_never_runs_the_command(
    run: Run, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    make = Boxes.make

    def broken(self: Boxes, *args: Any, **kwargs: Any) -> dict[str, Any]:
        job = make(self, *args, **kwargs)
        job["box"] = {"profile": "(nonsense", "read": None, "write": None, "internet": False}
        return job

    monkeypatch.setattr(Boxes, "make", broken)
    out = await run("touch ran")
    assert out.exit_code not in {0, None}
    assert not (home / "Enzo" / "ran").exists()


def _router(brain: ScriptedBrain) -> Router:
    b = {"api": "anthropic", "model": "m", "api_key_env": "K", "tier": "balanced"}
    config = BrainsConfig.model_validate({"brains": {"b": b}})
    return Router(config, build=lambda _c: brain, available=lambda _c: True)


async def test_the_card_lists_what_it_opens_and_a_changed_link_stops_it(home: Path) -> None:
    link = home / "out"
    link.symlink_to(home / "Documents")
    arguments = json.dumps({"command": "cat ~/out/diary.txt", "internet": True})
    asks = ToolCall(id="c", name="run_command", arguments_json=arguments)
    brain = ScriptedBrain([Message.assistant(tool_calls=(asks,))])
    registry = ToolRegistry(sh.shell_tools(home / "Enzo"))
    events = [e async for e in run_turn(_router(brain), registry, [Message.user("read it")])]
    (asked,) = [e for e in events if isinstance(e, ApprovalNeeded)]
    assert asked.request.summary == (
        "Run this in your Enzo folder, with internet (it could send files out), "
        "opening ~/Documents/diary.txt: cat ~/out/diary.txt"
    )
    link.unlink()
    link.symlink_to(home / ".config")
    done = await registry.execute(asked.request.call)
    assert done.status == "failed"
    assert "leads somewhere else" in done.result.content


async def _asks(home: Path, **arguments: object) -> tuple[ToolRegistry, list[AgentEvent]]:
    asks = ToolCall(id="c", name="run_command", arguments_json=json.dumps(arguments))
    brain = ScriptedBrain([Message.assistant(tool_calls=(asks,)), Message.assistant("ok")])
    registry = ToolRegistry(sh.shell_tools(home / "Enzo"))
    return registry, [e async for e in run_turn(_router(brain), registry, [Message.user("go")])]


async def test_a_hidden_file_has_its_own_card_and_a_key_has_none(home: Path) -> None:
    (home / ".new-tool").mkdir()
    (home / ".new-tool" / "settings.json").write_text("{}")
    conversation_var.set("hidden")
    read = {"command": "cat ~/.new-tool/settings.json"}
    _, events = await _asks(home, **read)
    assert not [e for e in events if isinstance(e, ApprovalNeeded)]
    _, events = await _asks(home, **read, hidden=["~/.new-tool/settings.json"])
    (asked,) = [e for e in events if isinstance(e, ApprovalNeeded)]
    assert asked.request.summary == (
        "Run this in your Enzo folder, reading ~/.new-tool/settings.json (hidden files can hold "
        "passwords or keys): cat ~/.new-tool/settings.json"
    )
    assert asked.request.session is None  # asked every time

    key = {"command": "cat ~/.ssh/id_test"}
    _, events = await _asks(home, **key, hidden=["~/.ssh"])
    assert not [e for e in events if isinstance(e, ApprovalNeeded)]
    _, events = await _asks(home, **key, outside_sandbox=True)  # nothing narrower would help
    assert [e for e in events if isinstance(e, ApprovalNeeded)]


async def test_running_outside_the_sandbox_is_the_last_way_out(run: Run, home: Path) -> None:
    conversation_var.set("last-way-out")
    outside = {"command": "cat $HOME/.s*/id_test", "outside_sandbox": True}
    _, events = await _asks(home, **outside)
    assert not [e for e in events if isinstance(e, ApprovalNeeded)]  # not tried inside yet

    # A path or the internet may be enough: asking for those comes first.
    await run("cd; cat Doc*/diary.txt; cat $PWD/Documents/diary.txt")
    wide = {
        "command": "cd; cat Doc*/diary.txt; cat $PWD/Documents/diary.txt",
        "outside_sandbox": True,
    }
    _, events = await _asks(home, **wide)
    assert not [e for e in events if isinstance(e, ApprovalNeeded)]

    failed = await run("cat $HOME/.s*/id_test")
    assert failed.exit_code != 0
    _, events = await _asks(home, **outside, why_outside="It needs your SSH key")
    (asked,) = [e for e in events if isinstance(e, ApprovalNeeded)]
    assert asked.request.summary == (
        "Run this in your Enzo folder, outside the sandbox (it can reach your whole computer): "
        "cat $HOME/.s*/id_test\nWhy: It needs your SSH key"
    )
    assert asked.request.session is None  # asked every time


async def test_what_no_sandbox_can_run_asks_to_leave_it_at_once(home: Path) -> None:
    """A push was told "in the sandbox first", then "not in the sandbox", then that the same call
    had failed already: it could not be done at all in that message."""
    conversation_var.set("a push, outside first")
    _, events = await _asks(home, command="git push -u origin tents", outside_sandbox=True)
    (asked,) = [e for e in events if isinstance(e, ApprovalNeeded)]
    assert "outside the sandbox" in (asked.request.summary or "")


async def test_the_step_says_that_the_sandbox_stopped_it(home: Path) -> None:
    conversation_var.set("step")
    asks = ToolCall(
        id="c", name="run_command", arguments_json='{"command": "cd; cat D*/diary.txt"}'
    )
    brain = ScriptedBrain([Message.assistant(tool_calls=(asks,)), Message.assistant("ok")])
    registry = ToolRegistry(sh.shell_tools(home / "Enzo"))
    messages = [Message.user("go")]
    events = [e async for e in run_turn(_router(brain), registry, messages)]
    (asked,) = [e for e in events if isinstance(e, ApprovalNeeded)]
    done = await registry.execute(asked.request.call)
    assert done.label == "Running a command: cd; cat D*/diary.txt (the sandbox stopped part of it)"


async def test_a_key_is_named_as_one_and_not_as_a_path_to_ask_for(run: Run) -> None:
    out = await run("cat ~/.ssh/id_test")
    assert out.refused is not None
    assert "Only a command outside the sandbox" in out.refused


def test_doctor_says_how_commands_are_boxed(monkeypatch: pytest.MonkeyPatch) -> None:
    mark, line = cli._check_boxes()
    assert (mark, line.startswith("Commands: each runs in its own sandbox")) == (cli.OK, True)
    monkeypatch.setattr(cli, "can_box", lambda: False)
    mark, line = cli._check_boxes()
    assert mark == cli.NOTE
    assert "can reach all of it" in line
