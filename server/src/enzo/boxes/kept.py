"""What a command may change in the folder it works in, but not for good (ADR 0118).

A box opens the whole folder (Linux cannot close one file inside an open folder), and two kinds of
file in it count for more than their folder:

- **Memory.md, People.md and Goals.md:** Enzo reads a change in them as the user's own words. While
  a command runs, nothing is read back from them; when it ends, a change is undone and the changed
  copy kept beside it, for the user.
- **A repository's git settings and hooks:** git runs what they name, later, outside any box. When
  the command ends, hooks are put back as they were, and settings that make git run something.
"""

import asyncio
import contextlib
import os
import re
import shutil
import subprocess
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

#: Files at the top of the Enzo folder that Enzo reads back as the user's own words.
OWN_WORDS = ("Memory.md", "People.md", "Goals.md")
#: How deep in the folder repositories are looked for.
_DEPTH = 3
#: Git settings that cannot make git run anything: the only ones a command may change for good.
_HARMLESS = re.compile(
    r"^(user\.(name|email)|init\.defaultbranch|branch\..*\.(remote|merge|rebase|pushremote)"
    r"|remote\..*\.(url|fetch|pushurl|tagopt|prune)|submodule\..*\.(url|active|branch)"
    r"|pull\.(rebase|ff)|push\.(default|autosetupremote)"
    r"|core\.(repositoryformatversion|filemode|bare|logallrefupdates|ignorecase"
    r"|precomposeunicode|symlinks|autocrlf|eol))$"
)


@dataclass
class _Held:
    """One file's content while commands run, shared by all that run at once."""

    commands: int
    body: bytes | None


_held: dict[Path, _Held] = {}


def reading_waits(path: Path) -> bool:
    """A command is running that could be changing ``path``: read it back later."""
    return path.absolute() in _held


def wrote(path: Path, body: str) -> None:
    """Enzo itself wrote ``path`` while a command runs: that copy counts from now on."""
    if (held := _held.get(path.absolute())) is not None:
        held.body = body.encode()


@dataclass
class Kept:
    #: What was put back, in plain words for the result.
    undone: list[str] = field(default_factory=list)


@asynccontextmanager
async def kept(top: Path, *, own_words: bool) -> AsyncIterator[Kept]:
    """Around one command that works in ``top``. ``own_words``: it is the Enzo folder, not a
    project (whose own Goals.md is only a file)."""
    files = [(top / name).absolute() for name in OWN_WORDS] if own_words else []
    for path in files:
        held = _held.setdefault(path, _Held(0, _body(path)))
        held.commands += 1
    repos = await asyncio.to_thread(lambda: [_Repo(p) for p in _repositories(top)])
    done = Kept()
    try:
        yield done
    finally:
        for path in files:
            held = _held[path]
            held.commands -= 1
            if _body(path) != held.body:
                _put_back(path, held.body)
                done.undone.append(path.name)
            if held.commands == 0:
                del _held[path]
        for repo in repos:
            done.undone += await asyncio.to_thread(repo.put_back, top)


def _body(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except OSError:
        return None


def _put_back(path: Path, body: bytes | None) -> None:
    if path.is_symlink() or path.exists():
        stamp = datetime.now().astimezone().strftime("%Y-%m-%d %H%M%S")
        path.replace(path.with_name(f"{path.stem} (changed by a command {stamp}){path.suffix}"))
    if body is not None:
        fresh = path.with_name(f".{path.name}.enzo")
        fresh.unlink(missing_ok=True)
        fresh.write_bytes(body)
        fresh.chmod(0o600)
        fresh.replace(path)


def _repositories(top: Path) -> Iterator[Path]:
    """The ``.git`` folders in ``top``, a few levels down."""
    folders = [(top, 0)]
    while folders:
        folder, depth = folders.pop()
        with contextlib.suppress(OSError):
            for entry in os.scandir(folder):
                if not entry.is_dir(follow_symlinks=False):
                    continue
                if entry.name == ".git":
                    yield Path(entry.path)
                elif depth < _DEPTH and entry.name != "node_modules":
                    folders.append((Path(entry.path), depth + 1))


class _Repo:
    def __init__(self, git: Path) -> None:
        self.git = git
        self.config = _body(git / "config")
        self.hooks = _hooks(git / "hooks")

    def put_back(self, top: Path) -> list[str]:
        undone = []
        config, hooks = self.git / "config", self.git / "hooks"
        if _body(config) != self.config and self._runs_something(config):
            _replace(config, self.config)
            undone.append(str(config.relative_to(top)))
        if (now := _hooks(hooks)) != self.hooks:
            if hooks.is_symlink():
                hooks.unlink()
            hooks.mkdir(exist_ok=True)
            for name in now:
                if now[name] != self.hooks.get(name):
                    _remove(hooks / name)
            for name, (body, mode) in self.hooks.items():
                if now.get(name) != (body, mode):
                    _replace(hooks / name, body)
                    (hooks / name).chmod(mode)
            undone.append(str(hooks.relative_to(top)))
        return undone

    def _runs_something(self, config: Path) -> bool:
        if config.is_symlink():
            return True
        before, now = _settings(self.config), _settings(_body(config))
        if before is None or now is None:
            return True  # unreadable: nothing vouches for it
        return any(not _HARMLESS.match(key) for key, _value in set(before) ^ set(now))


def _settings(body: bytes | None) -> list[tuple[str, str]] | None:
    """The settings in a git file, read by git itself, which runs nothing for that."""
    try:
        done = subprocess.run(
            ["git", "config", "--file", "-", "--no-includes", "--null", "--list"],  # noqa: S607
            input=body or b"",
            capture_output=True,
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if done.returncode != 0:
        return None
    text = done.stdout.decode("utf-8", errors="replace")
    pairs = (item.partition("\n") for item in text.split("\0") if item)
    return [(key.lower(), value) for key, _, value in pairs]


def _hooks(folder: Path) -> dict[str, tuple[bytes, int]]:
    found: dict[str, tuple[bytes, int]] = {}
    if folder.is_symlink():
        return {"": (os.fsencode(folder.readlink()), 0)}
    with contextlib.suppress(OSError):
        for path in folder.iterdir():
            with contextlib.suppress(OSError):
                found[path.name] = (path.read_bytes(), path.stat().st_mode & 0o777)
    return found


def _remove(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path, ignore_errors=True)
    else:
        path.unlink(missing_ok=True)


def _replace(path: Path, body: bytes | None) -> None:
    _remove(path)
    if body is not None:
        path.write_bytes(body)
