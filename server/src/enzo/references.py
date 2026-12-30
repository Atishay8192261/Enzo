"""``@`` file references (EZ-08, ADR 0076): the files a person may name in a message.

Typing ``@pl`` in either app lists matching files from the Enzo folder and the granted code
projects; the chosen one rides with the message as "Attached: <path>", and Enzo reads it with its
normal tools (a file outside the Enzo folder still asks first). Only files those tools may use are
offered: never Enzo's own ``.enzo`` folder, a hidden file or folder, ``.git``, a file that looks
like it holds keys, a link that leads out, or anything outside the folders.
"""

import asyncio
import contextlib
import os
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from enzo import programs
from enzo.coding.projects import Project, ProjectError, inside, secret_file
from enzo.coding.search import SearchError, kept, listed
from enzo.tools.files import FileToolError, Workspace

#: The most files one search returns.
MAX_FOUND = 20
#: The most files read from one folder, so a huge tree cannot stall the input.
MAX_LISTED = 5000


@dataclass(frozen=True)
class Found:
    #: As inserted after "@": "Documents/plan.docx", or "~/code/app/src/main.py" in a project.
    path: str
    #: "Enzo folder", or the project's name.
    where: str
    #: What the typed words are matched against: the path in the Enzo folder, or "app/src/main.py".
    match: str
    modified: float


def _offered(relative: str) -> bool:
    parts = PurePosixPath(relative).parts
    return not any(p.startswith(".") for p in parts) and not secret_file(relative)


def _leads_to_offered(path: Path, root: Path) -> bool:
    """Where a file really is, inside ``root`` (already resolved), passes the same checks as
    its own name: a link named ``notes/a.md`` to ``notes/.env`` is not offered."""
    try:
        real = path.resolve().relative_to(root).as_posix()
    except (OSError, ValueError):
        return False
    return _offered(real)  # hidden parts (".git", ".enzo" too) and key files


def enzo_files(workspace: Workspace) -> list[Found]:
    """Files in the Enzo folder the file tools accept (hidden ones and ``.enzo`` left out)."""
    root = workspace.resolve(".", folder_ok=True)
    found: list[Found] = []
    for current, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for name in sorted(names):
            relative = (Path(current) / name).relative_to(root).as_posix()
            if not _offered(relative):
                continue
            try:
                real = workspace.resolve(relative)  # a link out of the folder is refused
                if not real.is_file() or not _leads_to_offered(real, root):
                    continue
                modified = real.stat().st_mtime
            except (FileToolError, OSError):
                continue
            found.append(Found(relative, "Enzo folder", relative, modified))
            if len(found) >= MAX_LISTED:
                return found
    return found


async def project_files(project: Project) -> list[Found]:
    """A granted project's files (``.gitignore`` respected), as paths the user would type. The
    files are checked in a worker thread, at most ``MAX_LISTED`` of them: a huge project never
    holds up the gateway."""
    try:
        inside(project, ".", folder_ok=True)  # moved, removed or now a link: nothing
        files = await listed(project.path, project.path, rg=programs.find("rg"))
    except (ProjectError, SearchError, OSError):
        return []
    return await asyncio.to_thread(_checked, project, files)


def _checked(project: Project, files: list[str]) -> list[Found]:
    found: list[Found] = []
    root = project.path.resolve()
    # ripgrep lists in no fixed order: sorted, the budget keeps the same files every time
    for relative in sorted(files):
        if not _offered(relative) or not kept(project.path, relative):
            continue
        if not _leads_to_offered(project.path / relative, root):
            continue
        try:
            modified = (project.path / relative).stat().st_mtime
        except OSError:
            continue
        shown = f"{project.shown}/{relative}"
        found.append(Found(shown, project.name, f"{project.name}/{relative}", modified))
        if len(found) >= MAX_LISTED:
            break
    return found


def _subsequence(typed: str, text: str) -> bool:
    letters = iter(text)
    return all(c in letters for c in typed)


def _score(typed: str, found: Found) -> int | None:
    """Lower is better: the name starts with it, holds it, the path holds it, then loosely."""
    if not typed:
        return 0
    path = found.match.casefold()
    name = PurePosixPath(path).name
    if name.startswith(typed):
        return 0
    if typed in name:
        return 1
    if typed in path:
        return 2
    if _subsequence(typed, path):
        return 3
    return None


def rank(typed: str, files: list[Found], limit: int = MAX_FOUND) -> list[Found]:
    """The best matches for the typed words, most recently changed first among equals."""
    words = typed.strip().casefold()
    scored = [(s, -f.modified, f.path, f) for f in files if (s := _score(words, f)) is not None]
    return [f for *_, f in sorted(scored, key=lambda t: t[:3])[:limit]]


async def search(typed: str, workspace: Workspace | None, projects: list[Project]) -> list[Found]:
    files: list[Found] = []
    if workspace is not None:
        with contextlib.suppress(FileToolError, OSError):  # no Enzo folder yet: projects only
            files += await asyncio.to_thread(enzo_files, workspace)
    for theirs in await asyncio.gather(*(project_files(p) for p in projects)):
        files += theirs
    return rank(typed, files)
