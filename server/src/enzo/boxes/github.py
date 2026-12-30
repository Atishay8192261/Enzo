"""The few GitHub commands that run in a box with the sign-in of the user's own ``gh`` (ADR 0118).

Only looking at, opening and commenting on issues and pull requests, each in one exact form
(``_FORMS``). Everything else that needs the sign-in (a push, any other ``gh``) runs outside the
box, on the card that says so.

It is safe by how it is built, not by a list of what is bad:

- **Enzo writes the command line itself**, from the values it read: each flag in full with its
  value in the same word, the repository always named. The user's text never reaches a shell.
- **Its box holds nothing of the user's:** not the Enzo folder, no repository, no file but its own.
  So no setting, hook, link or pattern of a repository can make it run or send anything.
- The sign-in is a file in the command's own folder, closed to every other command and deleted with
  the box. ``gh`` is told a proxy that is not there for every address but GitHub's.
"""

import json
import os
import re
import shlex
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from enzo.boxes.kept import head, remotes
from enzo.boxes.reach import is_hidden

_REPO = re.compile(r"[\w-][\w.-]*/[\w-][\w.-]*", re.ASCII)
_ON_GITHUB = re.compile(
    r"(?:(?:https://|ssh://git@)github\.com/|git@github\.com:)([\w-][\w.-]*/[\w-][\w.-]*?)(?:\.git)?/?",
    re.ASCII,
)
_NAME = r"\w[\w ./:@+-]*"
#: What may stand after each flag. A text is any words: ``gh`` only sends it.
_VALUES = {
    "text": re.compile(r"[^\x00-\x08\x0b-\x1f\x7f\ud800-\udfff]*"),
    "name": re.compile(rf"{_NAME}(?:,{_NAME})*"),
    "who": re.compile(r"(?!.*copilot)(?:@me|[\w-]+)(?:,(?:@me|[\w-]+))*", re.ASCII | re.IGNORECASE),
    "branch": re.compile(r"(?:[\w-]+:)?\w[\w./-]*", re.ASCII),
    "repo": _REPO,
    "number": re.compile(r"[0-9]{1,9}"),
    "fields": re.compile(r"[A-Za-z]+(?:,[A-Za-z]+)*"),
    "state": re.compile(r"open|closed|merged|all"),
}
_LIST = {
    "--state": "state",
    "--limit": "number",
    "--label": "name",
    "--assignee": "who",
    "--author": "who",
    "--search": "text",
    "--json": "fields",
}
_WRITE = {"--title": "text", "--body": "text", "--label": "name", "--assignee": "who"}
_SHOW = {"--comments": "", "--json": "fields"}
#: Each command with its flags and what they take ("" for nothing).
_FORMS: dict[str, dict[str, str]] = {
    "issue list": _LIST,
    "issue view": _SHOW,
    "issue create": _WRITE,
    "issue comment": {"--body": "text"},
    "pr list": _LIST | {"--base": "branch", "--head": "branch"},
    "pr view": _SHOW,
    "pr create": _WRITE | {"--base": "branch", "--head": "branch", "--draft": ""},
    "pr comment": {"--body": "text"},
}
_NEEDED = {
    "issue create": {"--title", "--body"},
    "issue comment": {"--body"},
    "pr create": {"--title", "--body"},
    "pr comment": {"--body"},
}
_SHORT = {
    "-R": "--repo",
    "-t": "--title",
    "-b": "--body",
    "-l": "--label",
    "-a": "--assignee",
    "-A": "--author",
    "-s": "--state",
    "-L": "--limit",
    "-S": "--search",
    "-c": "--comments",
    "-B": "--base",
    "-H": "--head",
    "-d": "--draft",
}
#: What means something to ``sh`` outside quotes, besides ``&&`` and ``;``.
_SHELL = frozenset("$`|&<>(){}*?[]!\\")

ONLY = "github.com,.github.com,.githubusercontent.com"
#: Nothing listens there, and the box refuses it too.
NOWHERE = "http://127.0.0.1:9"


class NoRepositoryError(ValueError):
    """The command names no repository, and the folder it runs in does not say which one."""


@dataclass(frozen=True, slots=True)
class Form:
    """A command in one of the exact forms."""

    name: str
    flags: tuple[tuple[str, str], ...]
    number: str | None

    def said(self, flag: str) -> bool:
        return any(name == flag for name, _ in self.flags)

    def line(self, program: str) -> str:
        """The command line that runs. ``--flag=value`` is one word: a value is never a flag."""
        flags = [f"{name}={value}" if value else name for name, value in self.flags]
        number = [self.number] if self.number else []
        return shlex.join([program, *self.name.split(), *flags, *number])


def complete(command: str, folder: Path) -> str | None:
    """``command`` with the repository (and the branch of a pull request) named in it, so the card
    says where it goes; None when it is in none of the forms."""
    found = _read(command)
    if found is None:
        return None
    form, to = found
    more = ""
    at = (folder / to).resolve() if to else folder.resolve()
    if form.name == "pr create" and not form.said("--head"):
        branch = "" if is_hidden(at) else head(at) or ""
        if not _VALUES["branch"].fullmatch(branch):
            return None
        more += f" --head {branch}"
    if not form.said("--repo"):
        on = [] if is_hidden(at) else remotes(at)
        named = {m[1] for where in on if (m := _ON_GITHUB.fullmatch(where))}
        if len(named) != 1:
            msg = "Not run: say which repository on GitHub it is for: add -R owner/name" + (
                f" (here: {', '.join(sorted(named))})." if named else "."
            )
            raise NoRepositoryError(msg)
        more += f" -R {named.pop()}"
    whole = command.strip(" \t\n") + more
    return whole if exact(whole) else None


def exact(command: str) -> Form | None:
    """``command`` as one of the forms with nothing left open, or None."""
    found = _read(command)
    if found is None or not found[0].said("--repo"):
        return None
    form = found[0]
    return None if form.name == "pr create" and not form.said("--head") else form


def _read(command: str) -> tuple[Form, str | None] | None:
    """The form ``command`` is in, and the folder that a ``cd`` in front of it names."""
    try:
        parts = list(_parts(command))
        to = None
        if len(parts) == 2 and parts[1][1] and parts[0][0][0] == "cd" and len(parts[0][0]) == 2:
            to = parts.pop(0)[0][1]
        if len(parts) != 1:
            return None
        return _form(parts[0][0]), to
    except _NotPlainError:
        return None


def _form(words: list[str]) -> Form:
    name = " ".join(words[1:3])
    if words[0] != "gh" or name not in _FORMS:
        raise _NotPlainError
    kinds = _FORMS[name] | {"--repo": "repo"}
    flags: dict[str, str] = {}
    numbers: list[str] = []
    left = iter(words[3:])
    for word in left:
        if word[:1] != "-":
            numbers.append(word)
            continue
        flag, eq, value = word.partition("=")
        flag = _SHORT.get(flag, flag)
        kind = kinds.get(flag)
        if kind is None or flag in flags or (eq and (not kind or word[:2] != "--")):
            raise _NotPlainError
        value = value if eq or not kind else next(left, "")
        if kind and not (value and _VALUES[kind].fullmatch(value)):
            raise _NotPlainError
        flags[flag] = value
    wants = name.endswith((" view", " comment"))
    if len(numbers) != wants or not all(map(_VALUES["number"].fullmatch, numbers)):
        raise _NotPlainError
    if not _NEEDED.get(name, set()) <= set(flags):
        raise _NotPlainError
    return Form(name, tuple(flags.items()), numbers[0] if numbers else None)


class _NotPlainError(ValueError):
    """Text that a shell would do more with than run one program."""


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
            raise _NotPlainError
        return command[at:close], close + 1
    if c == '"':
        return _in_quotes(command, at)
    if c == "\\" and at < len(command):
        return command[at], at + 1
    if c in _SHELL or (first and c == "#"):
        raise _NotPlainError
    if first and c == "~":
        if command[at : at + 1] not in {"/", " ", "\t", "\n", ";", ""}:
            raise _NotPlainError
        return str(Path.home()), at
    return c, at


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
            raise _NotPlainError(msg)
        if c == "\\" and command[at : at + 1] in {'"', "\\", "$", "`", "\n"}:
            c = command[at].replace("\n", "")
            at += 1
        text += c
    raise _NotPlainError


# -- what the box is given ----------------------------------------------------------------------


def write_sign_in(folder: Path, token: str) -> None:
    """gh's own two files, as it writes them (JSON is YAML too)."""
    sign_in = {"github.com": {"oauth_token": token, "git_protocol": "https"}}
    for name, body in (("hosts.yml", sign_in), ("config.yml", {"version": "1"})):
        file = folder / name
        file.touch(mode=0o600)
        file.write_text(json.dumps(body), encoding="utf-8")


def settings(folder: Path) -> dict[str, str]:
    """The environment of ``gh`` in its box. ``folder``: what ``write_sign_in`` filled. Git, should
    ``gh`` start it, finds no repository and no settings."""
    env = {
        "PATH": "/usr/bin:/bin",
        "GH_CONFIG_DIR": str(folder),
        "GH_PROMPT_DISABLED": "1",
        "GH_NO_UPDATE_NOTIFIER": "1",
        "GH_PAGER": "cat",
        "GH_EDITOR": "false",
        "GH_BROWSER": "false",
        "GIT_DIR": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
    }
    for name in ("https_proxy", "http_proxy", "all_proxy"):
        env |= {name: NOWHERE, name.upper(): NOWHERE}
    return env | {"no_proxy": ONLY, "NO_PROXY": ONLY}
