"""What a command plainly needs beyond its box, read from its words before anyone is asked, so the
first card already says it (ADR 0118). Without this a download costs two yeses: one for a run that
can only fail, and one for the run that works. It decides nothing: it only adds to what the card
says, or says at once that the box can never do it. What it does not know keeps the longer way."""

import re
from collections.abc import Sequence

#: Where a program's name stands: at the start, after what joins commands, or after a word that
#: only starts another one. A folder in front of it (.venv/bin/pip) is part of it.
_AT = (
    r"(?:^|[;&|(\n]|\b(?:env|time|nohup|xargs|then|do|else)\s)[^\S\n]*"
    r"(?:\w+=\S*[^\S\n]+)*(?:[^\s;&|()]*/)?"
)
_MANAGER = (
    r"(?:pip3?|uv(?:\s+(?:pip|tool))?|python[\d.]*\s+-m\s+pip|poetry|pdm|pipx|npm|pnpm|yarn|bun|deno"
    r"|cargo|go(?:\s+mod)?|gem|bundle|composer|conda|playwright)"
)
_GETS = r"(?:install|add|sync|update|upgrade|get|ci|i|download|fetch|dlx|create|tidy|publish)"
_INTERNET = re.compile(
    rf"{_AT}(?:(?:curl|wget|aria2c|yt-dlp|npx|bunx|uvx|whois)\b|{_MANAGER}\s+(?:-\S+\s+)*{_GETS}\b"
    r"|git\s+(?:-C\s+\S+\s+)?(?:clone|fetch|pull|push|ls-remote)\b)"
)
_HERE = r"(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\])"
_THIS_COMPUTER = re.compile(
    rf"{_AT}(?:psql|pg_dump|createdb|dropdb|redis-cli|mysql|mongosh|python[\d.]*\s+-m\s+http\.server)\b"
    rf"|{_AT}(?:curl|wget|nc)\b[^\n;&|]*\s[\"']?(?:https?://)?{_HERE}"
)
_ADDRESS = re.compile(r"https?://\S*")
_NEVER = re.compile(
    rf"{_AT}(docker|podman|osascript|open|xdg-open|launchctl|systemctl|sudo|ssh|scp|sftp"
    r"|brew(?=\s+(?:install|upgrade|uninstall|update|tap|services)\b))(?=\s|$)"
)

_GIT = rf"{_AT}git(?:\s+(?:-C\s+\S+|--no-pager))*\s+"
#: What needs a sign-in or a key of the user's: every ``gh``, a push, and git over ssh.
_SIGNED_IN = re.compile(rf"{_AT}(gh)\s+(?!--?(?:version|help)\b)\S|{_GIT}(push)\b")
_GETS_MORE = re.compile(rf"{_GIT}(?:fetch|pull|ls-remote|remote\s+update)\b")
_BY_KEY = re.compile(
    rf"{_GIT}(?:clone|fetch|pull|ls-remote)\b[^\n;&|]*\s[\"']?(?:ssh://|[\w.-]+@[\w.-]+:)"
)
_OF_GITHUB = re.compile(r"ssh://|[\w.-]+@[\w.-]+:|https://(?:[^/@]*@)?github\.com/")
_FOLDER = re.compile(r"\s*cd\s+([^\s;&|'\"$]+)|\s*git\s+-C\s+([^\s;&|'\"$]+)")

_HEREDOC = re.compile(
    r"(<<-?\s*(['\"]?)(\w+)\2[^\n]*\n).*?(?:^\s*\3\s*$|\Z)", re.DOTALL | re.MULTILINE
)
_QUOTED = re.compile(r"""\\.|'[^']*(?:'|\Z)|"(?:\\.|[^"\\])*(?:"|\Z)""", re.DOTALL)
_COMMENT = re.compile(r"(?:^|(?<=\s))#[^\n]*")


def _programs(command: str) -> str:
    """``command`` without the texts in it: what a message, a note or a comment says starts no
    program. A quoted text is one word."""
    command = _HEREDOC.sub(r"\1", command)
    command = _QUOTED.sub(lambda text: re.sub(r"[\s;&|()]", "_", text[0]), command)
    return _COMMENT.sub("", command)


def internet(command: str) -> bool:
    """It gets or sends something over the internet: a download, an install, git with a server."""
    command = _programs(command)
    addresses = _ADDRESS.findall(command)
    here = [a for a in addresses if re.match(rf"https?://{_HERE}", a)]
    return bool(_INTERNET.search(command)) and not (here and here == addresses)


def this_computer(command: str) -> bool:
    """It uses a program on this computer: a local database, or a server it starts."""
    return bool(_THIS_COMPUTER.search(_programs(command)))


def folder_of(command: str) -> str:
    """The folder that ``command`` goes to first."""
    found = _FOLDER.match(command)
    return (found[1] or found[2]) if found else "."


def never_boxed(command: str, remotes: Sequence[str] = ()) -> str | None:
    """What in it no box can do: a program that works through another one, or that needs a key or
    a sign-in of the user's. ``remotes``: where the repository it works in goes to."""
    command = _programs(command)
    if found := _NEVER.search(command):
        return found[1]
    if found := _SIGNED_IN.search(command):
        return "gh" if found[1] else "git push"
    if _BY_KEY.search(command) or (
        _GETS_MORE.search(command) and any(map(_OF_GITHUB.match, remotes))
    ):
        return "git with the user's sign-in"
    return None
