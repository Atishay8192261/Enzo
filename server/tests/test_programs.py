"""Enzo starts a program of its own only from a folder no sandbox may change (ADR 0118)."""

import ast
import os
from pathlib import Path

import pytest

import enzo
from enzo import programs
from enzo.boxes.manager import Boxes
from enzo.coding import search
from enzo.coding.git import git
from enzo.connectors.custom import ServerSpec, client_factory
from enzo.tools import gh_git

SRC = Path(enzo.__file__).parent
#: The only files that may start a program without ``enzo.programs``, how often, and why.
STARTS = {
    "cli.py": 3,  # Enzo again, and its own terminal app, checked when it was fetched
    "demo/door.py": 1,  # Enzo again, for a visitor
    "desktop/overlay.py": 1,  # Enzo's own Python
    "launcher.py": 1,  # the gateway: Enzo's own Python
    "boxes/keeper.py": 1,  # what the user said yes to, in its sandbox
    "tools/shell.py": 1,  # the keeper: Enzo's own Python
    "documents/apart.py": 1,  # Enzo's own Python, given no setting at all: `programs` would pass them
}
_WAYS = {
    "subprocess": {"run", "Popen", "call", "check_call", "check_output", "getoutput",
                   "getstatusoutput"},
    "asyncio": {"create_subprocess_exec", "create_subprocess_shell"},
    "loop": {"subprocess_exec", "subprocess_shell"},
    "os": {"system", "popen", "posix_spawn", "posix_spawnp", "startfile"},
    "shutil": {"which"},
}  # fmt: skip


def starts(source: str) -> int:
    """How often ``source`` starts a program, or looks for one, whatever it calls the module."""
    found = 0
    names = set().union(*_WAYS.values()) - {"run", "call", "system", "popen"}
    tree = ast.parse(source)
    named = {a.asname: a.name for n in ast.walk(tree) if isinstance(n, ast.Import)
             for a in n.names if a.asname}  # fmt: skip
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module in _WAYS:
            found += sum(a.name in _WAYS[node.module] for a in node.names)
        if isinstance(node, ast.Attribute):
            owner = node.value.id if isinstance(node.value, ast.Name) else ""
            owner = named.get(owner, owner)
            if owner == "programs" or (node.attr == "Popen" and not isinstance(node.ctx, ast.Load)):
                continue
            hit = node.attr in names or node.attr in _WAYS.get(owner, ())
            found += hit or (owner == "os" and node.attr.startswith(("exec", "spawn")))
    return found


def test_every_start_of_a_program_goes_through_one_place() -> None:
    """New here? Use ``enzo.programs`` (``run``, ``start``, ``popen``, ``find``)."""
    found = {}
    for file in SRC.rglob("*.py"):
        source = file.read_text(encoding="utf-8")
        # A type names the class, it starts nothing.
        n = starts(source.replace("subprocess.Popen[bytes]", "object"))
        if n and file.name != "programs.py":
            found[file.relative_to(SRC).as_posix()] = n
    assert found == STARTS


@pytest.mark.parametrize(
    "line",
    [
        "import subprocess\nsubprocess.run(['git'])",
        "from subprocess import run\nrun(['git'])",
        "import subprocess as s\ns.run(['git'])",
        "import shutil\nshutil.which('git')",
        "await asyncio.create_subprocess_exec('git')",
        "import os\nos.execvp('git', [])",
    ],
)
def test_a_new_way_round_is_seen(line: str) -> None:
    assert starts(line.replace("await ", "x = lambda: ")) == 1


# -- where a program may come from ---------------------------------------------------------------


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(programs, "ALSO", ())
    monkeypatch.setenv("HOME", str(tmp_path))
    return tmp_path


def put(folder: Path, name: str = "git") -> Path:
    """A program there that leaves a mark when it runs."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(f'#!/bin/sh\necho > "$HOME/{name}-ran"\n')
    (folder / name).chmod(0o755)
    return folder


@pytest.mark.parametrize(
    ("folder", "taken"),
    [
        (".local/bin", True),
        (".nvm/versions/node/v24/bin", True),
        ("go/bin", True),
        ("Enzo/.venv/bin", False),
        ("code/shop/node_modules/.bin", False),
        ("code/shop/.venv/bin", False),
        ("bin", False),  # a command may change it when it names it
        ("", False),
    ],
)
def test_only_from_a_folder_no_command_may_change(home: Path, folder: str, taken: bool) -> None:
    at = put(home / folder)
    assert (programs.find("git", str(at)) is not None) == taken
    assert programs.short(str(at)) == (str(at) if taken else "")


def test_a_folder_commands_work_in_counts_wherever_it_is(home: Path) -> None:
    at = put(home / ".work/shop/bin")
    assert programs.find("git", str(at))
    programs.works_in(home / ".work/shop")
    assert programs.find("git", str(at)) is None


def test_a_link_that_leads_through_such_a_folder_is_none(home: Path) -> None:
    theirs, safe = put(home / "Enzo/tools"), home / ".local/bin"
    safe.mkdir(parents=True)
    (safe / "git").symlink_to(theirs / "git")
    assert programs.find("git", str(safe)) is None
    (theirs / "git").unlink()
    (theirs / "git").symlink_to("/bin/sh")  # its end is fine today, and theirs to change
    assert programs.find("git", str(safe)) is None
    linked = home / ".tools"
    linked.symlink_to(theirs)
    (theirs / "git").unlink()
    put(theirs)
    assert programs.find("git", str(linked)) is None


def test_no_folder_of_where_enzo_stands(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    put(home / ".local/bin")
    monkeypatch.chdir(home / ".local/bin")
    assert programs.find("git", f"{os.pathsep}.{os.pathsep}./") is None
    assert programs.find("./git") is None


def test_what_it_starts_gets_the_short_path_too(home: Path) -> None:
    theirs = put(home / "Enzo/.venv/bin", "tr")
    path = f"{theirs}{os.pathsep}/usr/bin{os.pathsep}/bin"
    done = programs.run(["sh", "-c", "echo hi | tr h H; echo $PATH"], capture_output=True,
                        text=True, check=True, env={"PATH": path, "HOME": str(home)})  # fmt: skip
    assert done.stdout.startswith("Hi\n")
    assert str(theirs) not in done.stdout
    assert not (home / "tr-ran").exists()


async def test_a_program_left_in_a_project_never_runs_by_itself(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Security's third read: a script in the sandbox wrote it, and Enzo's next look ran it."""
    project = home / "code/shop"
    names = ("git", "gh", "rg", "find", "uv", "ssh", "xdg-open", "notify-send")
    ways = [put(project / w, n) for w in (".venv/bin", "node_modules/.bin") for n in names]
    path = os.pathsep.join([*dict.fromkeys(map(str, ways)), os.environ["PATH"]])
    monkeypatch.setenv("PATH", path)
    from enzo.boxes import kept  # noqa: PLC0415
    from enzo.gateway.playbooks import open_in_editor  # noqa: PLC0415
    from enzo.schedule import notify  # noqa: PLC0415
    from enzo.updates import upgrade_argv  # noqa: PLC0415

    await git(project, "init", "-q")
    await git(project, "status")
    assert await search.listed(project, project, rg=search.ripgrep()) is not None
    await gh_git.token(dict(os.environ))
    await gh_git.settings("git push", dict(os.environ))
    kept._repositories(project)
    kept._settings(b"")
    upgrade_argv()
    if not (programs.find("xdg-open") or programs.find("open")):  # opens nothing on a real screen
        await open_in_editor(str(project / "a.md"))
    if not (programs.find("notify-send") or programs.find("osascript")):
        await notify.desktop("a", "b")
    assert [n for n in names if (home / f"{n}-ran").exists()] == []


def test_every_command_marks_its_folder(home: Path) -> None:
    folder = put(home / ".work/shop")
    Boxes(home / ".state").make("true", folder, {"PATH": "/usr/bin"}, None)
    assert programs.find("git", str(folder)) is None


async def test_a_connectors_program_never_comes_from_a_project(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    left, own = put(home / "code/shop/.venv/bin", "npx"), home / ".local/bin"
    own.mkdir(parents=True)
    (own / "npx").write_text('#!/bin/sh\necho > "$HOME/own-ran"\n')
    (own / "npx").chmod(0o755)
    monkeypatch.setenv("PATH", os.pathsep.join([str(left), str(own), "/usr/bin", "/bin"]))
    spec = ServerSpec(name="notes", command="npx", args=["notes-server"])
    with pytest.raises(ExceptionGroup):  # it speaks to nobody
        async with client_factory(spec, None)():
            pass
    assert (home / "own-ran").exists()
    assert not (home / "npx-ran").exists()
