"""The programs Enzo starts by itself (``git``, ``gh``, ``rg``, ``uv``, ``ssh``), and where it finds
them (ADR 0118).

A command in the sandbox may write in its own folder, so it could leave a program there that is
called ``git``. When Enzo was started from a terminal where a project is active (a Python
environment, ``node_modules/.bin``), that folder is on its ``PATH``, and Enzo's next look at the
repository would run it: outside the sandbox, with no card. So Enzo takes programs only from
folders that no sandbox may ever change, and what it starts gets that same short ``PATH``. The
commands the user says yes to keep their whole ``PATH``: they are not started here.

Every start of a program goes through this file; ``tests/test_programs.py`` fails on one that does
not.
"""

import asyncio
import os
import shutil
import subprocess
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

#: Folders commands worked in: never one to take a program from, wherever they lie.
_work: set[Path] = set()
#: Only for tests: folders with stand-ins.
ALSO: tuple[Path, ...] = ()
#: More links than this in a row is no installed program.
_MAX_LINKS = 16


def works_in(folder: Path) -> None:
    """Commands may write in ``folder``: the Enzo folder, a project."""
    _work.add(folder.resolve())


def _safe(folder: Path) -> bool:
    """No sandbox may ever change what lies in ``folder`` (a real path)."""
    from enzo.boxes.reach import KEPT_FROM_BOXES, OPEN_PLACES, TOOLS  # noqa: PLC0415 - a cycle

    if _in(folder, _work):
        return False
    if _in(folder, ALSO):
        return True
    home = Path.home().resolve()
    if folder.is_relative_to(home):
        # A hidden folder of the home folder itself: a project's own .venv is not one.
        first = folder.relative_to(home).parts[:1]
        return bool(first) and (first[0].startswith(".") or first[0] == "Library" or _in(
            folder, (home / tool for tool in TOOLS)
        ))  # fmt: skip
    return _in(folder, map(Path, KEPT_FROM_BOXES)) and not _in(folder, map(Path, OPEN_PLACES))


def _in(path: Path, folders: Iterable[Path]) -> bool:
    return any(path.is_relative_to(folder) for folder in folders)


def _leads_safely(program: Path) -> bool:
    """Every link on the way to what runs lies in a safe folder, and so does its end."""
    for _ in range(_MAX_LINKS):
        if not _safe(program.parent.resolve()):
            return False
        if not program.is_symlink():
            return True
        program = program.parent.resolve() / program.readlink()
    return False


def short(path: str | None) -> str:
    """``path`` (a ``PATH``) with only the folders no sandbox may change, as they are on disk."""
    folders = (path or os.defpath).split(os.pathsep)
    real = [Path(f).resolve() for f in folders if f.startswith("/")]
    return os.pathsep.join(dict.fromkeys(str(f) for f in real if _safe(f)))


def find(name: str, path: str | None = None) -> str | None:
    """Where the program ``name`` is, or None: from ``path``, else from Enzo's own ``PATH``. A
    whole path is looked at the same way."""
    if "/" in name:
        found = shutil.which(name) if name.startswith("/") else None
        return found if found and _leads_safely(Path(found)) else None
    for folder in short(path or os.environ.get("PATH")).split(os.pathsep):
        found = shutil.which(name, path=folder) if folder else None
        if found and _leads_safely(Path(found)):
            return found
    return None


def on_users_path(name: str, path: str) -> bool:
    """A command of the user's own would find ``name``. Never to start it here."""
    return shutil.which(name, path=path) is not None


def _ready(args: Sequence[str], settings: dict[str, Any]) -> list[str]:
    """``args`` with the program's whole path, and the short ``PATH`` in its settings. A path given
    whole is taken as it is: Enzo's own Python, a system tool, one ``find`` gave."""
    env: Mapping[str, str] = settings.get("env") or os.environ
    settings["env"] = {**env, "PATH": short(env.get("PATH"))}
    program = args[0] if os.path.isabs(args[0]) else find(args[0], env.get("PATH"))
    if program is None:
        raise FileNotFoundError(2, "No such program", args[0])
    return [program, *args[1:]]


def run(  # as subprocess takes them
    args: Sequence[str],
    **settings: Any,  # noqa: ANN401
) -> subprocess.CompletedProcess[Any]:
    """``subprocess.run`` for a program of Enzo's own choice."""
    words = _ready(args, settings)
    return subprocess.run(words, **settings)  # noqa: PLW1510, S603 - each caller says


def popen(
    args: Sequence[str],
    **settings: Any,  # noqa: ANN401
) -> subprocess.Popen[bytes]:
    """The same, left running."""
    words = _ready(args, settings)
    return subprocess.Popen(words, **settings)  # noqa: S603


async def start(
    *args: str,
    **settings: Any,  # noqa: ANN401
) -> asyncio.subprocess.Process:
    """The same, without waiting for it."""
    words = _ready(args, settings)
    return await asyncio.create_subprocess_exec(*words, **settings)
