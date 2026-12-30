"""What a command plainly needs beyond its box, read from its words before anyone is asked, so the
first card already says it (ADR 0118). Without this a download costs two yeses: one for a run that
can only fail, and one for the run that works. It decides nothing: it only adds to what the card
says, or says at once that the box can never do it. What it does not know keeps the longer way."""

import re

#: Where a program's name stands: at the start, after what joins commands, or after a word that
#: only starts another one. A folder in front of it (.venv/bin/pip) is part of it.
_AT = r"(?:^|[;&|(\n]|\b(?:env|time|nohup|xargs|then|do|else)\s)\s*(?:\w+=\S*\s+)*(?:[^\s;&|()]*/)?"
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
    rf"|{_AT}(?:curl|wget|nc)\b[^\n;&|]*\b{_HERE}"
)
_ADDRESS = re.compile(r"https?://\S*")
_NEVER = re.compile(
    rf"{_AT}(docker|podman|osascript|open|xdg-open|launchctl|systemctl|sudo|ssh|scp|sftp"
    r"|brew(?=\s+(?:install|upgrade|uninstall|update|tap|services)\b))(?=\s|$)"
)


def internet(command: str) -> bool:
    """It gets or sends something over the internet: a download, an install, git with a server."""
    addresses = _ADDRESS.findall(command)
    here = [a for a in addresses if re.match(rf"https?://{_HERE}", a)]
    return bool(_INTERNET.search(command)) and not (here and here == addresses)


def this_computer(command: str) -> bool:
    """It uses a program on this computer: a local database, or a server it starts."""
    return bool(_THIS_COMPUTER.search(command))


def never_boxed(command: str) -> str | None:
    """The program in it that no box can run: it works through another program, or with a key."""
    found = _NEVER.search(command)
    return found[1] if found else None
