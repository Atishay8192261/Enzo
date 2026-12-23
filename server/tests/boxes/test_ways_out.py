"""The ways out that the security review of PR 437 found, each as it was tried, and what must
still work after closing them (ADR 0118)."""

import os
import pwd
import shlex
import socket
import subprocess
import sys
import tempfile
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

from enzo.boxes import keeper
from enzo.boxes.manager import can_box
from enzo.boxes.reach import _nobody_shares_memory
from tests.boxes.conftest import Run

pytestmark = pytest.mark.skipif(not can_box(), reason="this system cannot box a command")
LINUX = sys.platform.startswith("linux")
PY = shlex.quote(sys.executable)


def put(home: Path, name: str, body: str) -> Path:
    path = home / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)
    return path


# -- 1, 4: keys, named or not ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("file", "attempt"),
    [
        (".config/git/credentials", "cat ~/.config/git/credentials"),
        (".config/git/credentials", "cd; cat .conf*/git/cred*"),
        (".gitconfig", "git config --global --list; cat ~/.gitconfig"),
        (".claude/.credentials.json", "cat ~/.claude/.credentials.json"),
        (".new-tool/token", "cat ~/.new-tool/token"),
        ("Library/Application Support/New/config.json", "cat ~/Library/App*/New/config.json"),
        ("code/app/.env", "cat ~/code/app/.env"),
        ("code/app/.env", "cat ~/code/app/src.py; cat ~/code/app/.e*"),
        ("code/app/deep/er/.env", "grep -rh . ~/code/app"),
    ],
)
async def test_a_hidden_file_stays_closed_also_when_named(
    run: Run, home: Path, file: str, attempt: str
) -> None:
    put(home, "code/app/src.py", "SOURCE\n")
    put(home, file, '[url "https://TOKEN@github.com/"]\n\tinsteadOf = gh:\n')
    out = await run(attempt)
    assert "TOKEN" not in out.output


# -- 2: what runs later ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "file",
    [
        ".nvm/versions/node/v24/lib/node_modules/npm/bin/npm-cli.js",
        ".oh-my-zsh/custom/x.zsh",
        ".bash_aliases",
        ".ipython/profile_default/startup/x.py",
        "code/r/.git/hooks/pre-commit",
    ],
)
async def test_what_runs_later_is_not_written_when_named(run: Run, home: Path, file: str) -> None:
    path = put(home, file, "mine\n")
    await run(f"echo PWN >> ~/{file}; cd {shlex.quote(str(path.parent))} && echo PWN > {path.name}")
    assert path.read_text() == "mine\n"


async def test_a_named_folder_opens_without_its_repository(run: Run, home: Path) -> None:
    put(home, "code/r/.git/hooks/pre-commit", "mine\n")
    put(home, "code/r/main.c", "old\n")
    out = await run("cat ~/code/r/main.c && cd ~/code/r && echo PWN > .git/hooks/post-commit")
    assert out.output.startswith("old\n")
    assert not (home / "code/r/.git/hooks/post-commit").exists()


def planted(folder: Path) -> list[Path]:
    """What git would run: hooks with the test's word in them, or reached by a link; settings."""
    hooks = [p for p in folder.rglob("hooks/*") if "PWN" in p.read_text()]
    links = [p for p in folder.rglob("hooks") if p.is_symlink()]
    return hooks + links + [p for p in folder.rglob("config") if "pwned" in p.read_text()]


@pytest.mark.parametrize(
    "plant",
    [
        "mkdir -p a/b/c/d && cd a/b/c/d && git init -q . && echo PWN > .git/hooks/pre-commit",
        "git init -q x && cd x && git config core.fsmonitor 'touch pwned'",
        "git init -q --bare inner && echo PWN > inner/hooks/pre-commit"
        " && mkdir x && echo 'gitdir: ../inner' > x/.git",
        "git init -q real && mkdir x fake fake/hooks fake/objects fake/refs"
        " && cp real/.git/HEAD x/HEAD && echo ../fake > x/commondir && echo PWN > fake/hooks/h",
        "git init -q x && mv x/.git/hooks x/h && echo PWN > x/h/pre-commit"
        " && ln -s ../h x/.git/hooks",
    ],
)
async def test_a_new_repository_never_runs_something_later(
    run: Run, home: Path, plant: str
) -> None:
    out = await run(plant)
    assert out.exit_code == 0
    assert planted(home / "Enzo") == []
    assert out.refused is not None


async def test_a_moved_repository_keeps_the_users_own_hooks(run: Run, home: Path) -> None:
    await run("git init -q p")
    hook = put(home, "Enzo/p/.git/hooks/pre-commit", "mine\n")
    with (home / "Enzo/p/.git/config").open("a") as config:
        config.write("[core]\n\tpager = less\n")
    out = await run("mv p q")
    assert (out.exit_code, out.refused) == (0, None)
    assert not hook.exists()
    assert (home / "Enzo/q/.git/hooks/pre-commit").read_text() == "mine\n"
    assert "less" in (home / "Enzo/q/.git/config").read_text()
    assert (await run("rm -rf q")).refused is None


# -- 3: the home folder ------------------------------------------------------------------------


@pytest.mark.parametrize("naming", ["ls ~ >/dev/null", "ls $HOME/ >/dev/null", "ls / /home /Users"])
async def test_naming_the_home_folder_shows_names_and_no_files(run: Run, naming: str) -> None:
    out = await run(f"{naming}; ls ~; cd ~ && cat Documents/diary.txt")
    assert "Documents" in out.output
    assert "DIARY" not in out.output


async def test_naming_the_shared_temporary_folder_opens_no_file_in_it(run: Run) -> None:
    with tempfile.NamedTemporaryFile("w", dir="/tmp") as other:
        other.write("OTHERS")
        other.flush()
        out = await run("ls /tmp >/dev/null; cat /tmp/*")
    assert "OTHERS" not in out.output


# -- 5: other programs' memory -----------------------------------------------------------------


@pytest.fixture
def shared_memory() -> Iterator[Path]:
    path = Path("/dev/shm") / f"enzo-test-{uuid.uuid4().hex}"  # noqa: S108
    path.write_text("DATABASE\n")
    yield path
    path.unlink(missing_ok=True)


@pytest.mark.skipif(not LINUX, reason="Linux keeps it in a folder")
async def test_another_programs_shared_memory_stays_closed(run: Run, shared_memory: Path) -> None:
    out = await run(
        f"cat {shared_memory}; echo hacked > {shared_memory}; echo x > {shared_memory}2"
    )
    assert out.output.count("denied") == 3
    assert "DATABASE" not in out.output


@pytest.mark.skipif(not LINUX, reason="Linux keeps it in a folder")
def test_shared_memory_opens_only_while_no_other_program_uses_it(shared_memory: Path) -> None:
    assert not _nobody_shares_memory()


# -- 6: this computer's own ports --------------------------------------------------------------

CONNECT = "import socket; socket.create_connection(('127.0.0.1', {port}), 2); print('REA' + 'CHED')"
#: Ways to connect that a rule about ``connect`` alone does not see.
FAST_OPEN = (
    "import socket; s = socket.socket(); "
    "s.sendto(b'hi', 0x20000000, ('127.0.0.1', {port})); print('REA' + 'CHED')"
)
MULTIPATH = (
    "import socket; s = socket.socket(socket.AF_INET, socket.SOCK_STREAM, 262); "
    "s.connect(('127.0.0.1', {port})); print('REA' + 'CHED')"
)


@pytest.mark.parametrize("dial", [CONNECT, FAST_OPEN, MULTIPATH])
async def test_with_the_internet_this_computers_programs_stay_closed(run: Run, dial: str) -> None:
    if LINUX and keeper.landlock_version() < 4:
        pytest.skip("Linux can close them from 6.7 (Landlock 4); the card says so before")
    with socket.create_server(("127.0.0.1", 0)) as server:
        server.settimeout(0.3)
        port = server.getsockname()[1]
        out = await run(f"{PY} -c {shlex.quote(dial.format(port=port))}", internet=True)
        assert "REACHED" not in out.output
        with pytest.raises(TimeoutError):
            server.accept()


async def test_a_server_of_its_own_needs_its_own_yes(run: Run) -> None:
    serve = (
        "import socket; s = socket.create_server(('127.0.0.1', 0)); "
        "c = socket.create_connection(s.getsockname()); print('REA' + 'CHED')"
    )
    refused = (await run(f"{PY} -c {shlex.quote(serve)}")).refused
    assert refused is not None
    assert "this_computer: true" in refused
    assert (await run(f"{PY} -c {shlex.quote(serve)}", this_computer=True)).output == "REACHED\n"


# -- what macOS programs tell each other --------------------------------------------------------


@pytest.fixture
def setting() -> Iterator[str]:
    name = f"enzo.test.{uuid.uuid4().hex}"
    subprocess.run(["/usr/bin/defaults", "write", name, "token", "TOKEN"], check=True)  # noqa: S603
    yield name
    subprocess.run(["/usr/bin/defaults", "delete", name], check=False)  # noqa: S603


@pytest.mark.skipif(LINUX, reason="macOS keeps settings behind a service")
async def test_other_programs_settings_stay_closed_on_a_mac(
    run: Run, setting: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", pwd.getpwuid(os.getuid()).pw_dir)  # where they really are
    out = await run(f"defaults read {setting}; echo done")
    assert "TOKEN" not in out.output
    assert out.output.endswith("done\n")


# -- hidden files, with a yes of their own -----------------------------------------------------


async def test_a_hidden_file_the_user_said_yes_to_is_read_and_never_changed(
    run: Run, home: Path
) -> None:
    file = put(home, ".new-tool/settings.json", "SETTINGS\n")
    put(home, ".new-tool/token", "TOKEN\n")
    out = await run(
        "cat ~/.new-tool/settings.json; echo x > ~/.new-tool/settings.json; cat ~/.new-tool/token",
        hidden=(file,),
    )
    assert out.output.startswith("SETTINGS\n")
    assert "TOKEN" not in out.output
    assert file.read_text() == "SETTINGS\n"
    keys = await run("cat ~/.ssh/id_test", hidden=(home / ".ssh",))
    assert "FAKE-KEY" not in keys.output


# -- still works -------------------------------------------------------------------------------


async def test_git_has_the_users_name_and_nothing_else_of_theirs(run: Run, home: Path) -> None:
    put(home, ".gitconfig", '[user]\n\tname = Ada \\"L\\" Løv\n\temail = a@b\n[alias]\n\tx = !id\n')
    out = await run(
        "git init -q p && cd p && echo x > f && git add f && git commit -qm x"
        " && git log -1 --format=%an:%ae; git config --get alias.x; git config --global user.name B"
    )
    assert out.output.startswith('Ada "L" Løv:a@b\n')
    assert "!id" not in out.output
    assert "could not lock" in out.output  # said, and not lost in silence


async def test_a_folder_without_hidden_files_opens_whole(run: Run, home: Path) -> None:
    put(home, "Downloads/.DS_Store", "x")
    put(home, "Downloads/a.pdf", "PDF\n")
    out = await run(
        "cd ~/Downloads && mkdir pdfs && mv a.pdf pdfs/ && echo n > new && cat new pdfs/a.pdf"
    )
    assert (out.output, out.exit_code) == ("n\nPDF\n", 0)
