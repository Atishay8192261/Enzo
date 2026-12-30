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
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

#: Files at the top of the Enzo folder that Enzo reads back as the user's own words.
OWN_WORDS = ("Memory.md", "People.md", "Goals.md")
#: Git settings that cannot make git run anything: the only ones a command may change for good.
_HARMLESS = re.compile(
    r"^(user\.(name|email)|init\.defaultbranch"
    r"|branch\..*\.(remote|merge|rebase|pushremote|description|(gh|vscode)-merge-base)"
    r"|remote\..*\.(url|fetch|pushurl|tagopt|prune|gh-resolved)|submodule\..*\.(url|active|branch)"
    r"|pull\.(rebase|ff)|push\.(default|autosetupremote)|fetch\.prune(tags)?"
    r"|merge\.(ff|conflictstyle)|rebase\.(autostash|autosquash)|diff\.(algorithm|renames)"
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
    before = await asyncio.to_thread(lambda: {p: _Repo.read(p) for p in _repositories(top)})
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
        done.undone += await asyncio.to_thread(_put_git_back, before, top)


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


def _repositories(top: Path) -> set[Path]:
    """Every folder in ``top``, at any depth, that git could take for a repository: one holds a
    ``HEAD``, whatever its name (``.git``, a bare repository, one that a ``.git`` file names), or
    another names it as the place of its settings and hooks (``commondir``)."""
    top = top.resolve()
    args = ["find", str(top), "(", "-name", "HEAD", "-o", "-name", "commondir", ")", "-print0"]
    found = subprocess.run(args, capture_output=True, check=False).stdout  # noqa: S603
    repos = set()
    for file in (Path(os.fsdecode(name)) for name in found.split(b"\0") if name):
        repo = file.parent
        if file.name == "commondir":
            named = (_body(file) or b"").decode("utf-8", "replace").strip()
            repo = Path(os.path.normpath(file.parent / named)).resolve()
            if not repo.is_relative_to(top):
                continue
        repos.add(repo)
    return repos


@dataclass(frozen=True)
class _Repo:
    config: bytes | None
    hooks: dict[str, tuple[bytes, int]]

    @classmethod
    def read(cls, git: Path) -> "_Repo":
        return cls(_body(git / "config"), _hooks(git / "hooks"))


def _put_git_back(before: dict[Path, _Repo], top: Path) -> list[str]:
    """Undoes what would make git run something. A repository that was not there before (made,
    copied, moved) keeps the hooks and settings that some repository here already had."""
    top = top.resolve()
    hooks = {hook for repo in before.values() for hook in repo.hooks.items()}
    settings = {s for repo in before.values() for s in _settings(repo.config) or []}
    undone = []
    for git in sorted(_repositories(top)):
        now, was = _Repo.read(git), before.get(git)
        if now == was:
            continue
        if now.hooks != (was.hooks if was else {}):
            wanted = was.hooks if was else {n: h for n, h in now.hooks.items() if (n, h) in hooks}
            keep = wanted | {n: h for n, h in now.hooks.items() if n.endswith(".sample")}
            if _put_hooks_back(git / "hooks", now.hooks, keep):
                undone.append(str((git / "hooks").relative_to(top)))
        config, after = git / "config", _settings(now.config)
        known = set(_settings(was.config) or []) if was else settings
        if config.is_symlink() or after is None:
            harmful = now.config is not None  # unreadable, or somewhere else: nothing vouches
        else:
            changed = set(after) ^ known if was else set(after) - known
            harmful = any(not _HARMLESS.match(key.lower()) for key, _ in changed)
        if harmful:
            _replace(config, was.config if was else _written(after or []).encode())
            undone.append(str(config.relative_to(top)))
    return undone


def runs_something(folder: Path) -> str | None:
    """What makes git run a program of the repository's own, or reads settings Enzo does not check:
    a hook, a setting, a submodule. None when nothing does."""
    git = _git_of(folder)
    if hooks := sorted(name for name in _hooks(git / "hooks") if not name.endswith(".sample")):
        return f".git/hooks/{hooks[0]}"
    if (git / "modules").exists():
        return "submodules"
    config = git / "config"
    settings = None if config.is_symlink() else _settings(_body(config))
    if settings is None:
        return ".git/config"
    return next((key for key, _ in settings if not _HARMLESS.match(key.lower())), None)


def remotes(folder: Path) -> list[str]:
    """The addresses that git in the repository at ``folder`` goes to."""
    settings = _settings(_body(_git_of(folder) / "config")) or []
    return [value for key, value in settings if re.fullmatch(r"remote\..*\.(push)?url", key)]


def _git_of(folder: Path) -> Path:
    """Where the repository at ``folder`` keeps its settings and hooks."""
    git = folder / ".git"
    if git.is_file():  # a worktree: the repository is elsewhere
        named = (_body(git) or b"").decode("utf-8", "replace").strip()
        git = (folder / named.removeprefix("gitdir:").strip()).resolve()
    common = (_body(git / "commondir") or b"").decode("utf-8", "replace").strip()
    return (git / common).resolve()


def nested(folder: Path) -> list[Path]:
    """The repositories inside the one at ``folder``: git looks into them too (``status``)."""
    args = ["find", str(folder), "-mindepth", "2", "-iname", ".git", "-prune", "-print0"]
    found = subprocess.run(args, capture_output=True, check=False).stdout  # noqa: S603
    return [Path(os.fsdecode(name)).parent for name in found.split(b"\0") if name]


def _put_hooks_back(
    folder: Path, now: dict[str, tuple[bytes, int]], keep: dict[str, tuple[bytes, int]]
) -> bool:
    if now == keep:
        return False
    if folder.is_symlink():
        folder.unlink()
    if "" in keep:  # the folder was a link: to there it goes back
        _remove(folder)
        folder.symlink_to(os.fsdecode(keep[""][0]))
        return True
    folder.mkdir(exist_ok=True)
    for name, hook in now.items():
        if hook != keep.get(name):
            _remove(folder / name)
    for name, (body, mode) in keep.items():
        if now.get(name) != (body, mode):
            _replace(folder / name, body)
            (folder / name).chmod(mode)
    return True


def harmless_git_settings() -> str:
    """The user's own git settings (name, email, how git merges) without what may hold a key, run
    something or lead elsewhere: helpers, aliases, rewritten addresses, hooks, included files."""
    home = Path.home()
    config = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
    files = (config / "git" / "config", home / ".gitconfig")
    return _written([setting for file in files for setting in _settings(_body(file)) or []])


def _written(settings: list[tuple[str, str]]) -> str:
    """``settings`` that run nothing, as a git file."""
    lines = []
    for key, value in settings:
        if not _HARMLESS.match(key.lower()):
            continue
        section, _, rest = key.partition(".")
        sub, _, name = rest.rpartition(".")
        head = f"{section} {_quoted(sub)}" if sub else section
        lines.append(f"[{head}]\n\t{name} = {_quoted(value)}\n")
    return "".join(lines)


def _quoted(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    return f'"{escaped}"'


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
    return [(key, value) for key, _, value in pairs]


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
