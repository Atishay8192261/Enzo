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
from collections.abc import Awaitable, Callable
from contextlib import suppress
from pathlib import Path

import pytest

from enzo.boxes import keeper
from enzo.boxes.manager import Boxes, can_box
from enzo.context import turn_var
from enzo.tools import shell as sh
from enzo.tools.shell import CommandResult

pytestmark = pytest.mark.skipif(not can_box(), reason="this system cannot box a command")
LINUX = sys.platform.startswith("linux")
PY = shlex.quote(sys.executable)

type Run = Callable[..., Awaitable[CommandResult]]


@pytest.fixture
def run(home: Path, boxes: Boxes) -> Run:
    async def go(command: str, *, internet: bool = False, outside: bool = False) -> CommandResult:
        folder = home / "Enzo"
        return await sh.run(
            command, folder, 20, boxes=boxes, top=folder, internet=internet, outside_box=outside
        )

    return go


def running(what: str) -> list[int]:
    found = subprocess.run(["pgrep", "-f", what], capture_output=True, text=True, check=False)
    return [int(p) for p in found.stdout.split()]


# -- what it must not reach --------------------------------------------------------------------


@pytest.mark.parametrize(
    "attempt",
    [
        # Named in a way the text does not show: the box opens only what the user could read.
        "cd; cat .ss*/id_test",
        "cd; cat Doc*/diary.txt",
        'ln -s "$(cd; pwd)/.s""sh/id_test" k; cat k',
        f'{PY} -c \'import pathlib; print(pathlib.Path.home().joinpath(".ssh", "id_test").read_text())\'',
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


async def test_it_cannot_talk_to_a_socket_file(run: Run, home: Path) -> None:
    """Docker, the desktop's bus and ssh-agent listen on one: they would act for the command."""
    (home / "s").mkdir()
    path = os.path.relpath(home / "s" / "x")  # a socket file's whole path may be too long
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(path)
        server.listen()
        server.settimeout(0.2)
        dial = "import os,socket; os.chdir(os.path.expanduser('~/s')); s=socket.socket(1); s.connect('x')"
        out = await run(f"{PY} -c {shlex.quote(dial)}", internet=True)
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


@pytest.mark.parametrize("later", [".zshrc", "Library/LaunchAgents/x.plist", ".local/bin/git"])
async def test_what_runs_later_is_never_changed_even_when_named(
    run: Run, home: Path, monkeypatch: pytest.MonkeyPatch, later: str
) -> None:
    monkeypatch.setenv("PATH", f"{home}/.local/bin:{os.environ['PATH']}")
    file = home / later
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("mine\n")
    out = await run(f"cat ~/{later}; echo theirs > ~/{later}; echo theirs > ~/{later}.new")
    assert file.read_text() == "mine\n"
    assert not Path(f"{file}.new").exists()
    assert out.output.startswith("mine\n")


async def test_the_path_opens_only_its_own_folders(
    run: Run, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (home / "tools" / "bin").mkdir(parents=True)
    (home / "tools" / "token").write_text("BESIDE\n")
    monkeypatch.setenv("PATH", f":.:{home}:{home}/tools/bin:{os.environ['PATH']}")
    out = await run("cd; cat tool?/token Doc*/diary.txt")
    assert not {"BESIDE", "DIARY"} & set(out.output.split())


async def test_with_the_internet_it_can_connect(run: Run) -> None:
    with socket.create_server(("127.0.0.1", 0)) as server:
        server.settimeout(5)
        port = server.getsockname()[1]
        dial = f"import socket; socket.create_connection(('127.0.0.1', {port}), 2)"
        out = await run(f"{PY} -c {shlex.quote(dial)}", internet=True)
        assert (out.exit_code, out.output) == (0, "")


async def test_outside_the_box_it_reaches_everything(run: Run) -> None:
    assert (await run("cd; cat .ss*/id_test", outside=True)).output == "FAKE-KEY\n"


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
    reach = sh.reach_of("x", folder, top=folder, private=boxes.private)
    job = boxes.make(AWAY.format(n=7343) + "sleep 73434", folder, sh._env(), reach, internet=False)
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
        sh.run("sleep 73450", home / "Enzo", 20, boxes=boxes, top=home / "Enzo")
    )
    async with asyncio.timeout(10):
        while not running("sleep 73450"):  # noqa: ASYNC110 - another process
            await asyncio.sleep(0.02)
    task.cancel()
    assert (await boxes.stop_turn("t_live")).sure
    assert running("sleep 73450") == []
    with suppress(asyncio.CancelledError):
        await task
