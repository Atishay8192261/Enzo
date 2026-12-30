"""The boxes on this computer: making one, and saying for sure when it is gone (ADR 0118).

Each box has a folder of its own (``<state>/boxes/<id>``), written before its first process starts:

- ``box.json``: which turn it belongs to, and the mark its processes carry. Its keeper holds a
  lock on it for as long as the keeper lives;
- ``tmp/``: the command's temporary folder and caches, gone with it;
- ``gitconfig``: the user's git settings that run nothing, name nothing secret and lead nowhere;
- ``gh/``: their GitHub sign-in, only for the few commands of ``enzo.boxes.github``.

The keeper deletes the folder once nothing of the command is left. So no folder means gone, a locked
one means its keeper is still stopping it, and one nobody holds has lost its keeper: then Enzo looks
for what is left itself. That is also how a turn cut off by a crash is cleaned up after it.
"""

import asyncio
import contextlib
import fcntl
import json
import os
import secrets
import shutil
import signal
import time
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from enzo import programs
from enzo.boxes import github, keeper, mac
from enzo.boxes.kept import harmless_git_settings
from enzo.boxes.line import COMMANDS, Line
from enzo.boxes.reach import Reach, openings
from enzo.context import turn_var
from enzo.paths import data_dir, private_dir, state_dir

#: In the environment of everything a command starts: finds it on Linux when its keeper is gone.
MARK = "ENZO_BOX"
#: Where tools put what they download, so nothing lands in (or is read from) the user's caches.
_CACHES = {
    "XDG_CACHE_HOME": "cache",
    "CARGO_HOME": "cargo",
    "GOCACHE": "go-build",
    "GOMODCACHE": "go-mod",
    "PIP_CACHE_DIR": "pip",
    "UV_CACHE_DIR": "uv",
    "npm_config_cache": "npm",
}
#: Settings of the user's that may hold keys: closed, and the tools told not to look for them.
_NO_SETTINGS = {"PIP_CONFIG_FILE": os.devnull, "npm_config_userconfig": os.devnull}


@dataclass(frozen=True, slots=True)
class Gone:
    """Whether everything asked about has stopped. ``sure`` is False when it may still run."""

    sure: bool
    #: What Enzo cannot vouch for, in plain words.
    unsure: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Space:
    """What one command is given besides its text."""

    boxes: "Boxes"
    #: The folder it may change: the Enzo folder, or a project.
    top: Path
    internet: bool = False
    #: Programs on this computer (a local database, a server the command starts).
    this_computer: bool = False
    #: Hidden files the user said yes to: read, never changed.
    hidden: tuple[Path, ...] = ()
    #: The user said yes to running it without a box.
    outside_sandbox: bool = False
    #: ``top`` is the Enzo folder: the files Enzo reads back in it are not the command's to change.
    own_words: bool = False
    #: Where the user's ``gh`` is, and its sign-in: for one of the few commands of
    #: ``enzo.boxes.github``.
    github: tuple[str, str] | None = field(default=None, repr=False)


def can_box() -> bool:
    """This computer can box a command: a Mac, or Linux with Landlock (5.13 and later)."""
    if keeper.LINUX:
        return keeper.landlock_version() > 0 and os.uname().machine in keeper.MACHINES
    return mac.SANDBOX_EXEC.exists()


def shuts_off_this_computer() -> bool:
    """A command with the internet can be kept from programs on this computer: a Mac, or Linux
    from 6.7."""
    return not keeper.LINUX or keeper.landlock_version() >= 4


class Boxes:
    def __init__(
        self, root: Path | None = None, *, private: Iterable[Path] = (), line: Line = COMMANDS
    ) -> None:
        self.root = root or state_dir() / "boxes"
        self.line = line
        #: Enzo's own folders: closed to every command, named or not.
        self.private = (*private, data_dir(), state_dir())

    def make(
        self,
        command: str,
        folder: Path,
        env: dict[str, str],
        reach: Reach | None,
        *,
        internet: bool = False,
        this_computer: bool = False,
        sign_in: tuple[str, str] | None = None,
    ) -> dict[str, Any]:
        """A new box for ``command``: what its keeper is told. ``reach`` None: no box (the user
        said yes to that), but still a keeper and a folder of its own. ``sign_in``: see
        ``Space.github``."""
        programs.works_in(folder)
        if reach is not None:
            programs.works_in(reach.top)
        name = secrets.token_hex(8)
        own = private_dir(private_dir(self.root) / name).resolve()
        tmp = private_dir(own / "tmp")
        mark = f"enzo.box.{name}"
        about = {"turn": turn_var.get(), "kind": "command", "mark": mark, "boot": _boot()}
        (own / "box.json").write_text(json.dumps(about), encoding="utf-8")
        network = {"internet": internet, "this_computer": this_computer}
        box: dict[str, Any] | None = None
        if reach is not None:
            settings = own / "gitconfig"
            settings.write_text(harmless_git_settings(), encoding="utf-8")
            env = env | _NO_SETTINGS | {"GIT_CONFIG_GLOBAL": str(settings)}
            given = [settings]
            if sign_in is not None:  # and nothing of the user's: no folder, no file
                program, token = sign_in
                form = github.exact(command)
                if form is None or Path(program).resolve().is_relative_to(reach.top):
                    msg = "only a few exact gh commands get the GitHub sign-in"
                    raise ValueError(msg)
                given = [private_dir(own / "gh"), Path(program).resolve()]
                github.write_sign_in(given[0], token)
                env |= github.settings(given[0])
                reach = replace(reach, top=tmp, named=(), hidden=())
                command, folder = form.line(program), tmp
            if keeper.LINUX:
                read, write = openings(reach, own, given)
                box = {"read": read, "write": write, **network}
            else:
                box = {"profile": mac.profile(reach, own, given, mark, **network)}
        env = env | {MARK: name, "TMPDIR": str(tmp)}
        env |= {setting: str(tmp / part) for setting, part in _CACHES.items()}
        return {
            "command": command,
            "folder": str(folder),
            "env": env,
            "own": str(own),
            "mark": mark,
            "box": box,
        }

    async def stop_turn(self, turn: str) -> Gone:
        """Waits until nothing of ``turn``'s boxes is left, stopping what lost its keeper. The turn
        itself must have ended (or Enzo died): that is what tells a keeper to stop."""
        return await self._settle(turn)

    async def recover(self) -> Gone:
        """At start, before any work goes on: everything an Enzo that died left behind."""
        return await self._settle(None)

    async def _settle(self, turn: str | None) -> Gone:
        folders = [own for own, about in self._all() if turn is None or about.get("turn") == turn]
        answers = await asyncio.gather(*(asyncio.to_thread(settle, own) for own in folders))
        unsure = tuple(a for a in answers if a is not None)
        return Gone(sure=not unsure, unsure=unsure)

    def _all(self) -> Iterator[tuple[Path, dict[str, Any]]]:
        if not self.root.is_dir():
            return
        for own in self.root.iterdir():
            yield own, _about(own)


def _about(own: Path) -> dict[str, Any]:
    try:
        about = json.loads((own / "box.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):  # gone meanwhile, or cut while it was written: never started
        return {}
    return about if isinstance(about, dict) else {}


def settle(own: Path, *, now: bool = False) -> str | None:
    """None once nothing of the box is left; else what cannot be vouched for. ``now``: its keeper
    has just ended without finishing, so the process it wrote down is still the command's."""
    until = time.monotonic() + keeper.STOP_S + 2
    while (held := _held(own)) and time.monotonic() < until:  # its keeper is stopping it
        time.sleep(0.02)
    about = _about(own)
    sure = not held
    if about and about.get("boot") == _boot():  # after a restart nothing of it can be left
        if now:
            with contextlib.suppress(OSError, ValueError):
                os.killpg(int((own / "first").read_text(encoding="ascii")), signal.SIGKILL)
        until = time.monotonic() + keeper.STOP_S
        while (left := _left(own.name, about)) and time.monotonic() < until:
            for pid in left:
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.kill(pid, signal.SIGKILL)
            time.sleep(0.02)
        # On Linux a program that cleared its settings carries no mark: Enzo cannot see it.
        sure = sure and not left and not keeper.LINUX
    shutil.rmtree(own, ignore_errors=True)
    return None if sure else "a command that lost its keeper: a program it started may still run"


def _held(own: Path) -> bool:
    """Its keeper is alive. One that is frozen holds it for ever, so waiting has a limit."""
    try:
        fd = os.open(own / "box.json", os.O_RDONLY | os.O_CLOEXEC)
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    finally:
        os.close(fd)
    return False


def _left(name: str, about: dict[str, Any]) -> list[int]:
    if not keeper.LINUX:
        return keeper.marked(str(about.get("mark", "")))
    wanted, found = f"{MARK}={name}".encode(), []
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit():
            with contextlib.suppress(OSError):  # gone already, or another user's
                if wanted in (entry / "environ").read_bytes().split(b"\0"):
                    found.append(int(entry.name))
    return found


def _boot() -> str:
    """This run of the computer: changes at every restart."""
    if keeper.LINUX:
        return Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
    return str(round(time.time() - time.clock_gettime(time.CLOCK_MONOTONIC_RAW), -2))
