"""GitHub from inside a box, with the sign-in of the user's own ``gh`` (ADR 0118).

The box keeps every key closed, so ``gh`` and ``git push`` could not work in it. A command gets the
sign-in only when all of it is ``git`` and ``gh``, read here the way ``sh`` reads it: no other
program, nothing the shell works out, no way of making the two run something else. Those two use the
sign-in and never show it, so nothing in the box can take it.

- The sign-in is a file in the command's own folder, closed to every other command and deleted with
  the box. It is never in the settings, where another program could read it.
- Both are told a proxy that is not there for every address but GitHub's, so they reach nobody else.
- A repository that has git run something (hooks, a filter) gets no sign-in: that program could read
  it. Such a command can only run outside the box, on the card that says so.
"""

import json
import os
import re
import shlex
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from enzo.boxes import allowed
from enzo.boxes.kept import nested, remotes, runs_something
from enzo.boxes.reach import Refusal, is_hidden

#: What git does with GitHub; the rest stays on this computer.
_REACHES = frozenset({"clone", "fetch", "ls-remote", "pull", "push", "remote"})
#: What means something to ``sh`` outside quotes, besides ``&&`` and ``;``.
_SHELL = frozenset("$`|&<>(){}*?[]!\\")
#: ``gh``, or a push, where a program's name stands: for nothing without the sign-in.
_NEEDS = re.compile(r"(?:^|[;&|(]\s*)(?:gh\s|git\b[^;&|\n]*\bpush\b)", re.MULTILINE)
#: An address, and one on GitHub.
_ADDRESS = re.compile(r"\w+://|[\w.-]+@[\w.-]+:")
_GITHUB = re.compile(r"(?:https?|ssh)://(?:[^/@]*@)?github\.com/|git@github\.com:", re.IGNORECASE)
_NAMED = re.compile(r"\b(?:git|gh)\b")

ONLY = "github.com,.github.com,.githubusercontent.com"
#: Nothing listens there, and the box refuses it too.
NOWHERE = "http://127.0.0.1:9"


class NotPlainError(ValueError):
    """A command that cannot get the sign-in, and the way on. ``rewrite``: other words may do."""

    def __init__(self, why: str, *, rewrite: bool = True) -> None:
        other = (
            "Write it that way: no pipes, $( ) or other programs, and long text in single quotes. "
            "If that is not possible, ask again with outside_sandbox: true."
        )
        super().__init__(
            "Not run: in the sandbox, the user's GitHub sign-in goes only to a command that is "
            f"only git and gh, joined with &&, and {why}. "
            + (other if rewrite else "Ask again with outside_sandbox: true.")
        )


class ElsewhereError(NotPlainError):
    """git goes somewhere else than GitHub, where the sign-in is of no use."""


@dataclass(frozen=True, slots=True)
class Plain:
    """A command that is only git and gh."""

    #: The folder it may change: the one it was given, or the repository that it goes to first.
    top: Path


def named(command: str) -> bool:
    return _NAMED.search(command) is not None


def needs(command: str) -> bool:
    """Without the sign-in ``command`` can only fail."""
    return _NEEDS.search(command) is not None


def plain(command: str, folder: Path, top: Path) -> Plain | None:
    """None when ``command`` is only git and gh but reaches nobody. Raises ``NotPlainError`` for
    anything else."""
    here, top = folder.resolve(), top.resolve()
    reaches = downloaded = moved = False
    repos: set[Path] = set()
    for i, (words, goes_on) in enumerate(_parts(command)):
        if downloaded:  # what arrived could be a repository with settings of a stranger's
            msg = "it goes on after a download"
            raise NotPlainError(msg)
        if moved and not goes_on:  # a cd that failed would leave the rest somewhere else
            msg = "after a cd it goes on without &&"
            raise NotPlainError(msg)
        program, *rest = words
        if program == "cd" and len(rest) == 1 and rest[0][:1] != "-":
            here = _cd(here, rest[0])
            if i == 0 and not here.is_relative_to(top) and not is_hidden(here):
                top = _repository(here) or top
            _inside(here, top)
            moved = i > 0 or not os.access(here, os.X_OK)
            continue
        if program not in {"git", "gh"}:
            msg = f"it also runs {program}"
            raise NotPlainError(msg)
        at = here
        if program == "git" and len(rest) > 1 and rest[0] == "-C":
            at = (here / rest[1]).resolve()
            _inside(at, top)
            rest = rest[2:]
        repo = _repository(at)
        asks = _asks(program, rest)
        _check_files(program, asks, at, repo, top)
        if program == "gh" or asks.name in _REACHES:
            reaches = True
            if program == "git":
                _check_where(asks.words, repo)
        downloaded = program == "gh" and asks.name.endswith(" download")
        repos |= {repo} if repo else set()
    for one in {n for repo in repos for n in (repo, *nested(repo))}:
        if what := runs_something(one):
            msg = f"this repository has git run programs of its own ({what})"
            raise NotPlainError(msg, rewrite=False)
    return Plain(top) if reaches else None


def _asks(program: str, rest: list[str]) -> allowed.Asks:
    try:
        return allowed.gh(rest) if program == "gh" else allowed.git(rest)
    except allowed.NotAllowedError as why:
        raise NotPlainError(str(why)) from why


def inside(folder: Path, top: Path) -> bool:
    return folder.resolve().is_relative_to(top)


def _cd(here: Path, to: str) -> Path:
    """Where ``cd`` goes. The shell takes ``link/..`` for the folder that ``link`` is in, the
    system for the one above what it leads to: only where both agree."""
    there = (here / to).resolve()
    if Path(os.path.normpath(here / to)).resolve() != there:
        msg = f"cd {to} goes back over a link"
        raise NotPlainError(msg)
    if _git_in(to):
        raise NotPlainError(_IN_GIT)
    return there


def _inside(folder: Path, top: Path) -> None:
    if not inside(folder, top):
        msg = f"it goes to {folder}, which is outside the folder it works in"
        raise NotPlainError(msg)


_IN_GIT = "it names the inside of a repository (.git), not only its folder"


def _git_in(path: str) -> bool:
    """``.git`` in ``path``, also as a Mac's disk takes it: any case, unseen letters left out."""
    parts = (p for p in path.split("/") if p.casefold() != "git")
    return any(re.sub(r"\W", "", p).casefold() == "git" for p in parts)


def _check_files(program: str, asks: allowed.Asks, at: Path, repo: Path | None, top: Path) -> None:
    """What a command names stays in the folder it works in, and out of ``.git``: git shows any
    file it is given two of, and gh sends one, the sign-in's own too."""
    within, words = top, asks.words
    if asks.name in {"clone", "repo clone"}:
        words = words[1:]
    elif asks.name in {"release create", "release upload"}:
        words = tuple(word.partition("#")[0] for word in words)  # tents.zip#The tents
    elif program == "gh" or asks.name in _REACHES:
        words = ()
    else:
        within = repo or top
        if asks.name == "diff" and repo is None and at.exists():
            msg = "git diff is not in a repository there"
            raise NotPlainError(msg)
    for name in (*asks.reads, *asks.writes, *words):
        if _git_in(name):
            raise NotPlainError(_IN_GIT)
        if not inside(at / name, within):
            msg = f"it names {name}, which is outside the folder it works in"
            raise NotPlainError(msg)


def _repository(at: Path) -> Path | None:
    """The folder of the repository that ``at`` is in."""
    home = Path.home().resolve()
    for folder in (at, *at.parents):
        if home.is_relative_to(folder):  # the home folder itself, or above it
            return None
        if (folder / ".git").exists():
            return folder
    return None


def _check_where(words: tuple[str, ...], repo: Path | None) -> None:
    named = [w for w in words if _ADDRESS.match(w)] or (remotes(repo) if repo else [])
    if any(not _GITHUB.match(where) for where in named):
        msg = "it goes somewhere else than GitHub"
        raise ElsewhereError(msg, rewrite=False)


def _parts(command: str) -> Iterator[tuple[list[str], bool]]:
    """The programs in ``command`` with their words, as ``sh`` takes them, and whether each runs
    only when the one before it worked (``&&``)."""
    goes_on, words = False, list[str]()
    word: str | None = None
    at = 0
    while at < len(command):
        if command.startswith("\\\n", at):  # a line that goes on in the next
            at += 2
            continue
        c = command[at]
        parted = c in "\n;" or command.startswith("&&", at)
        if not parted and c not in " \t":
            text, at = _piece(command, at, first=word is None)
            word = text if word is None else word + text
            continue
        at += 2 if c == "&" else 1
        if word is not None:
            words.append(word)
            word = None
        if parted and words:
            yield words, goes_on
            goes_on, words = c == "&", []
    if word is not None:
        words.append(word)
    if words:
        yield words, goes_on


def _piece(command: str, at: int, *, first: bool) -> tuple[str, int]:
    """The next bit of a word, without its quotes, and where it ends. ``first``: it starts one."""
    c = command[at]
    at += 1
    if c == "'":
        close = command.find("'", at)
        if close < 0:
            raise NotPlainError(_UNCLOSED)
        return command[at:close], close + 1
    if c == '"':
        return _in_quotes(command, at)
    if c == "\\" and at < len(command):
        return command[at], at + 1
    if c in _SHELL or (first and c == "#"):
        msg = f"it has a {c} outside quotes"
        raise NotPlainError(msg)
    if first and c == "~":
        if command[at : at + 1] not in {"/", " ", "\t", "\n", ";", ""}:
            msg = "it names another user's folder"
            raise NotPlainError(msg)
        return str(Path.home()), at
    return c, at


_UNCLOSED = "it has a quote that is never closed"


def _in_quotes(command: str, at: int) -> tuple[str, int]:
    """What a ``"`` holds, and where it ends."""
    text = ""
    while at < len(command):
        c = command[at]
        at += 1
        if c == '"':
            return text, at
        if c in "$`":
            msg = f"it has a {c} in double quotes, which the shell would work out"
            raise NotPlainError(msg)
        if c == "\\" and command[at : at + 1] in {'"', "\\", "$", "`", "\n"}:
            c = command[at].replace("\n", "")
            at += 1
        text += c
    raise NotPlainError(_UNCLOSED)


def refusal(output: str) -> Refusal | None:
    """What a command that failed was kept from: git and gh name the proxy that is not there."""
    if NOWHERE.partition("//")[2] not in output and "127.0.0.1 port 9" not in output:
        return None
    return Refusal(
        "Signed in to GitHub, a command in the sandbox reaches only GitHub, and this one went "
        "somewhere else too. Only a command outside the sandbox can do both.",
        narrower=False,
    )


# -- what the box is given ----------------------------------------------------------------------


def write_sign_in(folder: Path, token: str) -> None:
    """gh's own two files, as it writes them (JSON is YAML too)."""
    sign_in = {"github.com": {"oauth_token": token, "git_protocol": "https"}}
    for name, body in (("hosts.yml", sign_in), ("config.yml", {"version": "1"})):
        file = folder / name
        file.touch(mode=0o600)
        file.write_text(json.dumps(body), encoding="utf-8")


def settings(program: str, folder: Path, path: str, top: Path) -> dict[str, str]:
    """The environment for a command that is only git and gh. ``program``: where ``gh`` is.
    ``folder``: what ``write_sign_in`` filled. ``path``: where programs are looked for."""
    own = [p for p in path.split(":") if p[:1] == "/" and not Path(p).resolve().is_relative_to(top)]
    if str(Path(program).parent) not in own:
        own.append(str(Path(program).parent))
    github = "https://github.com"
    config = [
        ("credential.helper", ""),
        (f"credential.{github}.helper", f"!{shlex.quote(program)} auth git-credential"),
        (f"url.{github}/.insteadOf", "git@github.com:"),
        (f"url.{github}/.insteadOf", "ssh://git@github.com/"),
        ("protocol.allow", "never"),
        ("protocol.https.allow", "always"),
        ("safe.bareRepository", "explicit"),
        ("core.hooksPath", "/dev/null"),
        ("core.fsmonitor", "false"),
        ("submodule.recurse", "false"),
        ("fetch.recurseSubmodules", "false"),
    ]
    env = {
        "PATH": ":".join(own),
        "GH_CONFIG_DIR": str(folder),
        "GH_PROMPT_DISABLED": "1",
        "GH_NO_UPDATE_NOTIFIER": "1",
        "GH_PAGER": "cat",
        "GIT_PAGER": "cat",
        "GIT_EDITOR": "false",
        "GH_EDITOR": "false",
        "GH_BROWSER": "false",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CEILING_DIRECTORIES": str(Path.home().resolve()),
        "GIT_CONFIG_COUNT": str(len(config)),
    }
    for i, (key, value) in enumerate(config):
        env |= {f"GIT_CONFIG_KEY_{i}": key, f"GIT_CONFIG_VALUE_{i}": value}
    for name in ("https_proxy", "http_proxy", "all_proxy"):
        env |= {name: NOWHERE, name.upper(): NOWHERE}
    return env | {"no_proxy": ONLY, "NO_PROXY": ONLY}
