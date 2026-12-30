"""Project folders the user let Enzo work in, and the guard that keeps every path inside one
(ADR 0041).

A folder is granted once: by the user's own ``/projects add``, or by the brain on an approval
card that names the exact folder. Grants are listed and revoked by the user (``/projects``) or
the brain. Some folders are never granted, whatever the card says: the home folder or any folder
that holds it, ``~/Library``, a hidden folder (``.ssh``, ``.config``…) or one inside it, system
folders, and Enzo's own folders (it keeps the user's memory there, which only they edit).

Inside a project every path is resolved and must stay in it: ``..``, absolute paths elsewhere,
``~`` and links that lead out are refused, and so is ``.git`` (its hooks and config run code:
Enzo changes the repository only through its git steps). Names are compared ignoring case, as
macOS does, so ``.GIT/config`` is ``.git/config`` and ``~/library`` is ``~/Library``.
"""

import os
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from enzo import programs
from enzo.paths import shown
from enzo.store.schema import ProjectRow

#: Never granted, and never anything inside them.
SYSTEM_TREES = (
    "/bin",
    "/boot",
    "/dev",
    "/etc",
    "/lib",
    "/lib32",
    "/lib64",
    "/proc",
    "/run",
    "/sbin",
    "/sys",
    "/usr",
    "/System",
    "/Library",
    "/Applications",
    "/private/etc",
    "/private/var",
    "/var",
    "/cores",
)
#: Never granted themselves (folders inside them can be).
SYSTEM_ROOTS = (
    "/",
    "/home",
    "/Users",
    "/tmp",  # noqa: S108 - refused, not used
    "/private",
    "/private/tmp",
    "/opt",
    "/srv",
    "/root",
    "/mnt",
    "/media",
    "/Volumes",
    "/Network",
)
#: Inside a project, the parts no file step touches.
PROJECT_HIDDEN = (".git",)
#: Files that often hold passwords or keys: reading one asks first, searches skip them, and a
#: project's notes file that links to one is never read.
_SECRET = re.compile(
    r"^(\.env(\..*)?|.*\.(pem|key|p12|pfx|keystore|jks)|id_(rsa|dsa|ecdsa|ed25519)(\..*)?|"
    r"\.npmrc|\.pypirc|\.netrc|\.git-credentials|credentials(\..*)?|secrets?(\..*)?)$",
    re.IGNORECASE,
)
_EXAMPLE = re.compile(r"\.(example|sample|template|dist)$", re.IGNORECASE)


class ProjectError(Exception):
    """A plain-language reason, for the brain to relay or the user to read."""


@dataclass(frozen=True, slots=True)
class Project:
    id: int
    name: str
    path: Path

    @property
    def shown(self) -> str:
        """As the user would type it: ``~/code/app``."""
        return shown(self.path)


def _fold(path: Path | str) -> str:
    return PurePosixPath(path).as_posix().casefold()


def _within(path: Path, base: Path | str) -> bool:
    """``path`` is ``base`` or inside it, ignoring case."""
    p, b = _fold(path), _fold(base).rstrip("/")
    return p == b or p.startswith(f"{b}/") or b == ""


_OWN = "Enzo keeps its own files there (your memory, settings and chats)"


def check_folder(
    raw: str,
    *,
    own: Sequence[Path] = (),
    workspace: Path | None = None,
    home: Path | None = None,
) -> Path:
    """The real folder ``raw`` names, if Enzo may be granted it; else a ``ProjectError``.
    ``workspace``: the Enzo folder, one of ``own``, where the file tools work without a grant."""
    if "\x00" in raw or not raw.strip():
        msg = "that is not a folder path"
        raise ProjectError(msg)
    home = (home or Path.home()).resolve()
    given = Path(raw.strip()).expanduser()
    if not given.is_absolute():
        msg = f"give the folder's full path, like ~/code/{given.name or 'app'}"
        raise ProjectError(msg)
    folder = given.resolve()
    if not folder.is_dir():
        msg = f"{shown(folder)} is not a folder on this computer"
        raise ProjectError(msg)
    why = _never(folder, home, own)
    if why == _OWN and workspace and _within(folder, workspace.expanduser().resolve()):
        msg = (
            f"{shown(folder)} needs no grant: it is in the Enzo folder, where Enzo already works. "
            "Its files toolbox reads and changes files there, and runs commands"
        )
        raise ProjectError(msg)
    if why is not None:
        msg = f"Enzo does not work in {shown(folder)}: {why}"
        raise ProjectError(msg)
    return folder


def _never(folder: Path, home: Path, own: Sequence[Path]) -> str | None:  # noqa: PLR0911
    """Why ``folder`` (resolved) is never a project, or None."""
    if _within(home, folder):
        return "it is your home folder or holds it; choose a project folder inside it"
    if _within(folder, home / "Library"):
        return "it is in ~/Library, where apps keep their own data"
    if any(part.startswith(".") for part in folder.parts[1:]):
        return "it is a hidden folder or inside one (settings and keys live there)"
    if any(_fold(folder) == _fold(root) for root in SYSTEM_ROOTS):
        return "it is a system folder"
    if any(_within(folder, tree) for tree in SYSTEM_TREES) and not _within(folder, home):
        return "it is a system folder"
    for mine in own:
        real = mine.expanduser().resolve()
        if _within(folder, real) or _within(real, folder):
            return _OWN
    return None


def inside(project: Project, relative: str, *, folder_ok: bool = False) -> Path:
    """The real path of ``relative`` in the project, refused unless it stays inside it."""
    if "\x00" in relative:
        msg = "that is not a file path"
        raise ProjectError(msg)
    root = project.path
    if root.resolve() != root or not root.is_dir():
        msg = (
            f"the folder {project.shown} moved, was removed or became a link; grant the "
            "project again"
        )
        raise ProjectError(msg)
    # Never trimmed: " app.py" is another file than "app.py", and the card names the real one.
    text = relative if relative.strip() else "."
    if text.startswith("~"):
        msg = f"{text} is not inside {project.name}; use a path like src/app.py"
        raise ProjectError(msg)
    target = (root / text).resolve()  # an absolute path inside the project is fine too
    if not target.is_relative_to(root):
        msg = f"{text} is not inside the project {project.name}; Enzo only works inside it"
        raise ProjectError(msg)
    if target == root and not folder_ok:
        msg = "that is the project folder itself, not a file"
        raise ProjectError(msg)
    parts = target.relative_to(root).parts
    if any(p.casefold() == h for p in parts for h in PROJECT_HIDDEN):
        msg = f"{text} is inside .git; Enzo changes the repository only through its git steps"
        raise ProjectError(msg)
    return target


def secret_file(path: str) -> bool:
    name = PurePosixPath(path).name
    return bool(_SECRET.match(name)) and not _EXAMPLE.search(name)


class Projects:
    """The granted folders, kept in the database."""

    def __init__(
        self, engine: AsyncEngine, *, own: Sequence[Path] = (), workspace: Path | None = None
    ) -> None:
        self._session = async_sessionmaker(engine, expire_on_commit=False)
        self.own = tuple(own)
        self.workspace = workspace

    def check(self, raw: str) -> Path:
        return check_folder(raw, own=self.own, workspace=self.workspace)

    async def grant(self, raw: str) -> Project:
        folder = self.check(raw)
        programs.works_in(folder)
        async with self._session() as s:
            found = await s.scalar(select(ProjectRow).where(ProjectRow.path == str(folder)))
            if found is not None:
                return _project(found)
            row = ProjectRow(path=str(folder), name=folder.name)
            s.add(row)
            try:
                await s.commit()
            except IntegrityError:  # granted at the same moment elsewhere
                await s.rollback()
                again = await s.scalar(select(ProjectRow).where(ProjectRow.path == str(folder)))
                if again is None:
                    raise
                return _project(again)
            return _project(row)

    async def all(self) -> list[Project]:
        async with self._session() as s:
            rows = await s.scalars(select(ProjectRow).order_by(ProjectRow.id))
            projects = [_project(r) for r in rows]
        for project in projects:
            programs.works_in(project.path)
        return projects

    async def find(self, which: str) -> Project:
        """A granted project by its number, name or folder path."""
        text = which.strip()
        projects = await self.all()
        if text.lstrip("#").isdigit():
            number = int(text.lstrip("#"))
            hit = [p for p in projects if p.id == number]
        else:
            paths = _spellings(text)
            hit = [
                p for p in projects if str(p.path) in paths or p.name.casefold() == text.casefold()
            ]
        if len(hit) == 1:
            return hit[0]
        if hit:
            numbers = ", ".join(f"#{p.id} {p.shown}" for p in hit)
            msg = f"more than one project is called {text}: {numbers}; give its number"
            raise ProjectError(msg)
        known = ", ".join(f"#{p.id} {p.name} ({p.shown})" for p in projects) or "none yet"
        msg = (
            f"{text} is not a project Enzo may work in (granted: {known}). Ask to grant the "
            "folder first."
        )
        raise ProjectError(msg)

    async def revoke(self, which: str) -> Project:
        project = await self.find(which)
        async with self._session() as s:
            await s.execute(delete(ProjectRow).where(ProjectRow.id == project.id))
            await s.commit()
        return project


def _spellings(text: str) -> set[str]:
    """The folder paths ``text`` may mean (none if it is a name)."""
    if "/" not in text:
        return set()
    given = Path(text).expanduser()
    return {os.path.normpath(given), str(given.resolve())}


def _project(row: ProjectRow) -> Project:
    return Project(id=row.id, name=row.name, path=Path(row.path))
