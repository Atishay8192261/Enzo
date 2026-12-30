"""Git reaching github.com with the sign-in the user's own ``gh`` has (ADR 0132 #8).

A command Enzo runs gets no key helper (``SSH_AUTH_SOCK``), so an ssh address often fails, and git
over https has nobody to ask for a password. When ``gh`` is signed in, git in that one command asks
``gh`` instead: settings in the command's environment, never in the user's own git settings. A
command could already use that sign-in by calling ``gh``, so this opens nothing new."""

import asyncio
import contextlib
import os
import re
import shlex
import shutil
import signal
from collections.abc import Mapping
from pathlib import Path

#: Where installers put it, for a gateway started without the user's own PATH (a login item).
USUAL = ("/opt/homebrew/bin/gh", "/usr/local/bin/gh", "/home/linuxbrew/.linuxbrew/bin/gh")
_NAMED = re.compile(r"\b(?:git|gh)\b")
#: What reaches a server. A script that runs git inside is not seen, and works as it did.
_REACHES = re.compile(
    r"\b(?:git|gh)\b.*\b(?:clone|fetch|pull|push|remote|submodule|lfs|pr|repo)\b", re.DOTALL
)
_SETUP = re.compile(r"\bauth\s+setup-git\b")
_BARE_CLONE = re.compile(
    r"\bgit\s+clone\s+(?:--?[\w-]+(?:[= ]\d+)?\s+)*([\w.-]+)(?=\s*(?:$|[;&|\n]))"
)
_HTTPS = "https://github.com"
_SSH = ("git@github.com:", "ssh://git@github.com/")
#: Any public repository answers whether ssh works here: GitHub's own command.
_ANY_REPO = "git@github.com:cli/cli.git"
_CHECK_TIMEOUT_S = 10


class NotNeededError(ValueError):
    """A command that would change the user's git settings for good, for nothing, or that git
    cannot run."""


def installed() -> str | None:
    """Where ``gh`` is on this computer, if it is."""
    return shutil.which("gh") or next((p for p in USUAL if shutil.which(p)), None)


def refuse_setup(command: str) -> None:
    """Refuses ``gh auth setup-git``: it writes to the user's own git settings what each command
    here gets by itself."""
    if _SETUP.search(command):
        msg = (
            "Not run: it changes the user's git settings for good. Git already signs in as gh "
            "here: run the git command itself."
        )
        raise NotNeededError(msg)


def refuse_bare_clone(command: str, folder: Path) -> None:
    """Refuses ``git clone name``: git takes a lone name for a folder here. ``gh`` finds it among
    the user's own repositories."""
    for name in _BARE_CLONE.findall(command):
        if not (folder / name).exists():
            msg = (
                f"Not run: git clone needs the whole address. If {name} is the user's own "
                f"repository on GitHub, run: gh repo clone {name}"
            )
            raise NotNeededError(msg)


async def token(env: Mapping[str, str]) -> tuple[str, str] | None:
    """Where ``gh`` is, and its sign-in for github.com. None when it is not signed in. For a box
    (``enzo.boxes.github``): it goes nowhere else."""
    program = installed()
    if program is None:
        return None
    said = await _said((program, "auth", "token", "--hostname", "github.com"), env)
    return (program, said) if said else None


async def settings(command: str, env: Mapping[str, str]) -> dict[str, str]:
    """What ``command`` gets on top of ``env``. Nothing when it names neither git nor ``gh``, or
    ``gh`` is not signed in. Ssh that works is left alone."""
    program = installed() if _NAMED.search(command) else None
    if program is None:
        return {}
    path = env.get("PATH", os.defpath)
    if shutil.which("gh", path=path) is None:
        path = f"{path}{os.pathsep}{Path(program).parent}"
    out = {"PATH": path}
    if not _REACHES.search(command) or not await _works(
        (program, "auth", "token", "--hostname", "github.com"), env
    ):
        return out
    helper = f"credential.{_HTTPS}.helper"
    # The empty one first: git hands a password that worked to every helper it knows, which would
    # leave a copy of gh's in the Mac's Keychain.
    config = [(helper, ""), (helper, f"!{shlex.quote(program)} auth git-credential")]
    if not await _works(("git", "ls-remote", _ANY_REPO, "HEAD"), env):
        config += [(f"url.{_HTTPS}/.insteadOf", address) for address in _SSH]
    out["GIT_CONFIG_COUNT"] = str(len(config))
    for i, (key, value) in enumerate(config):
        out |= {f"GIT_CONFIG_KEY_{i}": key, f"GIT_CONFIG_VALUE_{i}": value}
    return out


async def _works(words: tuple[str, ...], env: Mapping[str, str]) -> bool:
    """Whether ``words`` ends well."""
    return await _said(words, env) is not None


async def _said(words: tuple[str, ...], env: Mapping[str, str]) -> str | None:
    """What ``words`` prints, when it ends well. It runs
    outside every repository: git runs the program a repository's own settings name for ssh, and
    nobody approved that."""
    try:
        proc = await asyncio.create_subprocess_exec(
            *words,
            cwd=os.sep,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            env={**env, "GIT_TERMINAL_PROMPT": "0"},
            start_new_session=True,
        )
    except OSError:
        return None
    try:
        async with asyncio.timeout(_CHECK_TIMEOUT_S):
            out, _ = await proc.communicate()
            return out.decode("utf-8", errors="replace").strip() if proc.returncode == 0 else None
    except TimeoutError:
        return None
    finally:  # also when the turn was stopped: nothing it started keeps running
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)
        await asyncio.shield(proc.wait())
