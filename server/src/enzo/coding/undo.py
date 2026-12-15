"""Undo of Enzo's own changes in a granted code project (ADR 0056 #10, backlog EZ-19).

Each change ``edit_code`` or ``write_code_file`` makes is noted in Enzo's data folder, one log
per project, never inside the user's repository: the chat, the file, a copy of what was there
before (an edit) and the SHA-256 of what Enzo left. ``undo_code_change`` takes the newest one
back, by the same rules as the Enzo folder's undo: only this chat's changes, never over a later
change (Enzo's, in any chat, or the user's own), and byte for byte.
"""

import contextlib
import hashlib
import os
import shutil
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ValidationError

from enzo.coding.projects import Project, ProjectError, inside
from enzo.context import current_conversation
from enzo.paths import private_dir

LOG = "changes.jsonl"


class CodeChange(BaseModel):
    """A change Enzo made to a file of a project."""

    id: str
    #: The chat it was made in (None outside a chat, e.g. a test).
    chat: str | None
    kind: Literal["created", "edited"]
    #: The project's folder when the change was made: a log never applies to another folder.
    project: str
    #: Inside the project, like ``src/app.py``.
    path: str
    #: The file before an edit, inside this project's log folder.
    kept: str | None
    #: SHA-256 of what Enzo left: an undo first checks the file still holds it.
    sha256: str
    at: datetime


class _Undone(BaseModel):
    undone: str


class ProjectChanges:
    """The change logs, one folder per project under ``folder`` (Enzo's data folder)."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def note(
        self,
        project: Project,
        rel: str,
        before: bytes | None,
        after: bytes,
        write: Callable[[Path, bytes], None],
    ) -> None:
        """Keeps ``before`` (the file's bytes, None for a new file), writes ``after`` with
        ``write``, then notes it. The copy is made first, so a change is never made without one;
        if the note fails, the file is put back as it was, so no change stands without one."""
        kept = None
        if before is not None:
            kept = f"history/{uuid.uuid4().hex}"
            self._copy(project, kept, before)
        path = inside(project, rel)
        write(path, after)
        change = CodeChange(
            id=uuid.uuid4().hex,
            chat=_chat(),
            kind="created" if before is None else "edited",
            project=str(project.path),
            path=rel,
            kept=kept,
            sha256=_sha256(after),
            at=datetime.now(UTC),
        )
        try:
            self._append(project, change.model_dump_json())
        except OSError as exc:
            if before is None:
                path.unlink(missing_ok=True)
            else:
                write(path, before)
            msg = f"Enzo could not note the change, so {rel} is as it was: {exc.strerror}"
            raise ProjectError(msg) from exc

    def last(self, project: Project, rel: str | None = None) -> CodeChange:
        """Enzo's newest change to this project in this chat not undone yet (to ``rel``)."""
        changes, undone = self._changes(project)
        for change in reversed(changes):
            if change.chat == _chat() and change.id not in undone and rel in {None, change.path}:
                return change
        where = f"to {rel} " if rel else ""
        msg = f"Enzo made no change {where}in {project.name} in this chat that it can undo"
        raise ProjectError(msg)

    def check(self, project: Project, change: CodeChange) -> tuple[str, str]:
        """Refuses (``ProjectError``) an undo that would lose anything; else the file's text now
        and after the undo, for the card's diff."""
        changes, undone = self._changes(project)
        newest = next(
            (c for c in reversed(changes) if c.path == change.path and c.id not in undone), None
        )
        if (
            newest is None
            or newest.id != change.id
            or self._changed_through_another(project, change)
        ):
            msg = (
                f"Enzo changed {change.path} again since (here or in another chat), so this older "
                "change cannot be undone on its own"
            )
            raise ProjectError(msg)
        path = inside(project, change.path)
        if path != project.path / change.path:
            # The name now leads elsewhere (a link the user made): undo would act on another file.
            msg = f"{change.path} is now a link to another file, so Enzo will not undo through it"
            raise ProjectError(msg)
        if not path.is_file() or _sha256(path.read_bytes()) != change.sha256:
            msg = (
                f"{change.path} changed after Enzo's change, so undoing it would lose those "
                "changes; read the file and edit it instead"
            )
            raise ProjectError(msg)
        now = path.read_bytes().decode("utf-8", errors="replace")
        if change.kind == "created":
            return now, ""
        return now, self._kept(project, change).read_bytes().decode("utf-8", errors="replace")

    def undo(
        self, project: Project, change_id: str, write: Callable[[Path, bytes], None]
    ) -> tuple[str, str]:
        """Undoes the pinned change if it is still the newest to its file: its path and what
        the undo did.
        ``write`` writes a file of the project fully or not at all, keeping its mode."""
        changes, undone = self._changes(project)
        change = next((c for c in changes if c.id == change_id), None)
        if change is None or change.chat != _chat() or change.id in undone:
            msg = "that change was already undone, or was not made in this chat"
            raise ProjectError(msg)
        self.check(project, change)
        path = inside(project, change.path)
        now = path.read_bytes()
        # What the undo replaces is kept too, outside the project: nothing is lost by an undo.
        self._copy(project, f"history/{uuid.uuid4().hex}", now)
        target = self._area(project) / "trash" / uuid.uuid4().hex / path.name

        def put_back() -> None:
            if change.kind == "created":
                shutil.move(target, path)
            else:
                write(path, now)

        if change.kind == "created":
            private_dir(target.parent)
            shutil.move(path, target)
            did = f"moved {change.path}, which Enzo made, out of {project.name} to Enzo's trash"
        else:
            write(path, self._kept(project, change).read_bytes())
            did = f"put back the version of {change.path} from before Enzo's edit"
        try:
            self._append(project, _Undone(undone=change.id).model_dump_json())
        except OSError as exc:
            # Unnoted, the undo would stick: the log would still offer this change. Undo it.
            put_back()
            msg = f"Enzo could not note the undo, so {change.path} is as it was: {exc.strerror}"
            raise ProjectError(msg) from exc
        return change.path, did

    def _area(self, project: Project) -> Path:
        """This project's folder, readable by the user only (it holds paths and file copies)."""
        private_dir(self.folder)
        return private_dir(self.folder / str(project.id))

    def _copy(self, project: Project, name: str, data: bytes) -> None:
        target = self._area(project) / name
        private_dir(target.parent)
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)

    def _append(self, project: Project, line: str) -> None:
        fd = os.open(self._area(project) / LOG, os.O_RDWR | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "r+b") as f:
            # A line cut short by a full disk must never run into this one: start a new line.
            torn = f.seek(0, os.SEEK_END) > 0 and os.pread(f.fileno(), 1, f.tell() - 1) != b"\n"
            f.write((b"\n" if torn else b"") + line.encode() + b"\n")

    def _changes(self, project: Project) -> tuple[list[CodeChange], set[str]]:
        changes, undone = _read(self._area(project) / LOG)
        # A log kept for a project id that now names another folder is not this project's.
        return [c for c in changes if c.project == str(project.path)], undone

    def _changed_through_another(self, project: Project, change: CodeChange) -> bool:
        """Whether a grant that overlaps this one (a folder inside it, or one holding it) changed
        the same file at or after ``change``: its log is another project's."""
        mine = self._area(project)
        file = project.path / change.path
        for log in self.folder.glob(f"*/{LOG}"):
            if log.parent == mine:
                continue
            changes, undone = _read(log)
            if any(
                Path(c.project) / c.path == file and c.id not in undone and c.at >= change.at
                for c in changes
            ):
                return True
        return False

    def _kept(self, project: Project, change: CodeChange) -> Path:
        area = self._area(project).resolve()
        kept = (area / (change.kept or "")).resolve()
        if change.kept is None or not kept.is_relative_to(area) or not kept.is_file():
            msg = f"Enzo no longer has the version of {change.path} from before its edit"
            raise ProjectError(msg)
        return kept


def _read(log: Path) -> tuple[list[CodeChange], set[str]]:
    """A log's changes and the ids undone; a damaged line (cut short, even inside a character)
    is skipped."""
    changes: list[CodeChange] = []
    undone: set[str] = set()
    try:
        lines = log.read_bytes().splitlines()
    except FileNotFoundError:
        return changes, undone
    for line in lines:
        try:
            changes.append(CodeChange.model_validate_json(line))
        except ValidationError:
            with contextlib.suppress(ValidationError):
                undone.add(_Undone.model_validate_json(line).undone)
    return changes, undone


def _chat() -> str | None:
    chat = current_conversation()
    return None if chat is None else str(chat)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
