"""Running git in a project, safely for a repository Enzo did not write.

A repository's own config can run programs on read-only commands (``core.fsmonitor`` on status,
an external diff or textconv driver on diff): Enzo turns those off on every call. Git never asks
for a password in a terminal (there is none), and nothing is paged or colored.
"""

import asyncio
import contextlib
import os
import signal
from pathlib import Path

from enzo import programs
from enzo.tools.shell import _env

SAFE = ("-c", "core.fsmonitor=false", "-c", "core.pager=cat", "-c", "color.ui=false")
GIT_TIMEOUT_S = 60
MAX_GIT_OUTPUT = 400_000


class GitError(Exception):
    """git said no, in its own words."""


def env() -> dict[str, str]:
    e = _env()
    e["GIT_TERMINAL_PROMPT"] = "0"
    e["GIT_OPTIONAL_LOCKS"] = "0"
    return e


async def git(root: Path, *args: str, ok: tuple[int, ...] = (0,)) -> str:
    """``git args`` in ``root``; its output, or a ``GitError`` with what it printed."""
    proc = await programs.start(
        "git",
        *SAFE,
        *args,
        cwd=root,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env(),
        start_new_session=True,
    )
    try:
        async with asyncio.timeout(GIT_TIMEOUT_S):
            out, err = await proc.communicate()
    except BaseException:  # stopped or too slow: nothing it started keeps running
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
        with contextlib.suppress(Exception):
            await asyncio.shield(proc.wait())
        raise
    if proc.returncode not in ok:
        words = err.decode("utf-8", "replace").strip() or out.decode("utf-8", "replace").strip()
        raise GitError(words.splitlines()[-1] if words else f"git {args[0]} failed")
    return out.decode("utf-8", "replace")[:MAX_GIT_OUTPUT]


async def is_repo(root: Path) -> bool:
    try:
        top = (await git(root, "rev-parse", "--show-toplevel")).strip()
    except GitError:
        return False
    return Path(top) == root  # git prints the real path


async def head(root: Path) -> str | None:
    try:
        return (await git(root, "rev-parse", "--verify", "-q", "HEAD")).strip() or None
    except GitError:
        return None
