"""Finding files and text in a project: ripgrep when it is installed, plain Python otherwise.

Both skip what git ignores (ripgrep reads ``.gitignore``; the fallback asks ``git ls-files`` in a
repository) and ``.git`` itself, never follow links out of the project, and stop at a limit.
"""

import asyncio
import contextlib
import fnmatch
import json
import os
import re
import shutil
import signal
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from enzo.coding.git import SAFE, env

MAX_FILE_BYTES = 2_000_000
MAX_LINE_CHARS = 300


class SearchError(Exception):
    """A plain-language failure (a bad pattern)."""


@dataclass(frozen=True, slots=True)
class Hit:
    path: str
    line: int
    text: str


def ripgrep() -> str | None:
    return shutil.which("rg")


async def _run(*args: str, cwd: Path) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        *args,
        cwd=cwd,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env(),  # plain settings only: never Enzo's keys or tokens
        start_new_session=True,
    )
    try:
        out, err = await proc.communicate()
    except BaseException:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
        raise
    return proc.returncode or 0, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")


def _matches(path: str, pattern: str) -> bool:
    """gitignore-like: a pattern without ``/`` matches the file's name at any depth."""
    if "/" not in pattern:
        return fnmatch.fnmatchcase(PurePosixPath(path).name, pattern)
    return PurePosixPath(path).full_match(pattern)


async def list_files(root: Path, folder: Path, *, rg: str | None) -> list[str]:
    """Every file under ``folder`` (paths relative to ``root``), ignored ones left out."""
    return sorted(f for f in await listed(root, folder, rg=rg) if kept(root, f))


async def listed(root: Path, folder: Path, *, rg: str | None) -> list[str]:
    """The files ``list_files`` starts from, not yet checked with ``kept`` (a caller with a
    budget checks them off the event loop, ADR 0076)."""
    base = folder.relative_to(root).as_posix()
    where = "." if base == "." else base
    if rg is not None:
        code, out, err = await _run(
            rg, "--no-config", "--files", "--hidden", "-g", "!.git", "--", where, cwd=root
        )
        if code not in (0, 1):
            raise SearchError(err.strip() or "the file search failed")
        files = out.splitlines()
    elif (root / ".git").exists():
        code, out, _err = await _run(
            "git",
            *SAFE,
            "ls-files",
            "-z",
            "--cached",
            "--others",
            "--exclude-standard",
            "--",
            where,
            cwd=root,
        )
        if code == 0:
            files = [f for f in out.split("\0") if f]
        else:
            files = await asyncio.to_thread(_walk, root, folder)
    else:
        files = await asyncio.to_thread(_walk, root, folder)
    clean = [PurePosixPath(f).as_posix().removeprefix("./") for f in files]
    return list(dict.fromkeys(clean))


def _walk(root: Path, folder: Path) -> list[str]:
    found: list[str] = []
    for current, dirs, names in os.walk(folder, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d != ".git")
        found.extend((Path(current) / n).relative_to(root).as_posix() for n in names)
    return found


def kept(root: Path, relative: str) -> bool:
    """A real file inside the project (a link is kept only if it stays inside)."""
    if any(p.casefold() == ".git" for p in PurePosixPath(relative).parts):
        return False
    path = root / relative
    try:
        return path.is_file() and path.resolve().is_relative_to(root)
    except OSError:
        return False


async def find(root: Path, folder: Path, pattern: str, *, rg: str | None) -> list[str]:
    files = await list_files(root, folder, rg=rg)
    base = folder.relative_to(root).as_posix()
    prefix = "" if base == "." else f"{base}/"
    return [f for f in files if _matches(f.removeprefix(prefix), pattern)]


async def grep(  # noqa: PLR0913 - keyword-only search options
    root: Path,
    folder: Path,
    pattern: str,
    *,
    glob: str | None,
    ignore_case: bool,
    fixed: bool,
    limit: int,
    rg: str | None,
) -> tuple[list[Hit], bool]:
    """Lines that match, and whether there were more than ``limit``."""
    if rg is not None:
        return await _rg(root, folder, pattern, glob, ignore_case, fixed, limit, rg)
    flags = re.IGNORECASE if ignore_case else 0
    try:
        regex = re.compile(re.escape(pattern) if fixed else pattern, flags)
    except re.error as exc:
        raise SearchError(f"the pattern is not a valid regular expression: {exc}") from exc
    hits: list[Hit] = []
    for f in await (
        find(root, folder, glob, rg=None) if glob else list_files(root, folder, rg=None)
    ):
        path = root / f
        if path.stat().st_size > MAX_FILE_BYTES:
            continue
        data = path.read_bytes()
        if b"\0" in data[:8192]:
            continue  # binary
        for number, line in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
            if regex.search(line):
                if len(hits) == limit:
                    return hits, True
                hits.append(Hit(f, number, line[:MAX_LINE_CHARS]))
    return hits, False


async def _rg(  # noqa: PLR0913, PLR0917
    root: Path,
    folder: Path,
    pattern: str,
    glob: str | None,
    ignore_case: bool,
    fixed: bool,
    limit: int,
    rg: str,
) -> tuple[list[Hit], bool]:
    base = folder.relative_to(root).as_posix()
    args = [rg, "--no-config", "--json", "--hidden", "-g", "!.git", "--max-filesize", "2M"]
    if glob:
        args += ["-g", glob]
    if ignore_case:
        args.append("-i")
    if fixed:
        args.append("-F")
    args += ["-e", pattern, "--", "." if base == "." else base]
    code, out, err = await _run(*args, cwd=root)
    if code not in (0, 1):
        raise SearchError(err.strip().splitlines()[-1] if err.strip() else "the search failed")
    hits: list[Hit] = []
    for raw in out.splitlines():
        event = json.loads(raw)
        if event.get("type") != "match":
            continue
        data = event["data"]
        path = PurePosixPath(data["path"].get("text", "")).as_posix().removeprefix("./")
        if not kept(root, path):
            continue
        if len(hits) == limit:
            return hits, True
        text = data["lines"].get("text", "").rstrip("\n")
        hits.append(Hit(path, data["line_number"], text[:MAX_LINE_CHARS]))
    return hits, False
