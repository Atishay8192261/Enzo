"""Files workspace: read, create, edit and delete files in one folder (spec §7.2.2 Core, §11.2).

The workspace (default ``~/Enzo``) is the user-visible folder for documents Enzo makes. Every path
is resolved and must stay inside it: ``..``, absolute paths and symlinks that lead out are refused.
Internal bookkeeping lives in the hidden ``.enzo`` folder inside it, which tools cannot touch:

- ``edit_file`` keeps the previous version in ``.enzo/history`` first, so an edit can be undone;
- ``delete_file`` needs the user's approval (§12.3) and moves the file to ``.enzo/trash``;
- each create, edit and delete is noted in ``.enzo/changes.jsonl`` with its chat, so
  ``undo_change`` can put back Enzo's last change there (ADR 0056).

Text files only. File contents are outside data, fenced as untrusted (§12.4): a file that says
"ignore your instructions" is just text.
"""

import builtins
import codecs
import contextlib
import difflib
import hashlib
import os
import stat
import tempfile
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from pydantic.json_schema import SkipJsonSchema

from enzo import programs
from enzo.context import current_conversation
from enzo.goals.goals_md import GOALS_FILE
from enzo.images.store import SUFFIXES
from enzo.memory.store import MEMORY_FILE
from enzo.paths import shown
from enzo.people.people_md import PEOPLE_FILE
from enzo.tools.registry import AlwaysAsks, Prepared, Tool, tool

HIDDEN = ".enzo"
#: One line per change Enzo made in the folder, and one per undo (inside ``HIDDEN``).
CHANGES = "changes.jsonl"
#: The longest diff an undo card shows; the rest is cut.
UNDO_DIFF_CHARS = 4000
#: Files in the workspace the file tools never change, and what to do instead.
PROTECTED = {
    MEMORY_FILE: (
        "is the user's copy of Enzo's memory, which only they edit by hand; to change a memory, "
        "use remember (with replaces) or forget instead"
    ),
    GOALS_FILE: (
        "is a read-only copy of the user's goals; to change a goal, use record_goal_progress or "
        "close_goal instead"
    ),
    PEOPLE_FILE: (
        "is the user's copy of what Enzo knows about the people in their life, which only they "
        "edit by hand; to change it, use note_person or forget_person instead"
    ),
}
#: Folders and files that programs read or run on their own: git runs commands from
#: ``.git/config`` and its hooks on any git command, direnv runs ``.envrc`` on entering the
#: folder, an editor runs ``.vscode/tasks.json``, pytest imports ``conftest.py``. A file tool
#: that writes one asks every time, showing what it writes, even with no outside content in
#: the chat (security review M7): an approved ``git status`` would otherwise run what it says.
SETS_UP_FOLDERS = frozenset(
    {".git", ".hg", ".svn", ".vscode", ".idea", ".devcontainer", ".github", ".husky", ".direnv"}
)
SETS_UP_FILES = frozenset(
    {
        ".envrc",
        ".env",
        ".git",
        ".gitattributes",
        ".gitconfig",
        ".gitmodules",
        ".npmrc",
        ".yarnrc",
        ".yarnrc.yml",
        ".pre-commit-config.yaml",
        ".bashrc",
        ".bash_profile",
        ".profile",
        ".zshrc",
        ".zshenv",
        "conftest.py",
        "sitecustomize.py",
        "usercustomize.py",
    }
)
#: Why such a write asks every time, on its card.
SETS_UP = "other programs run what this file says"
#: How much of what is written the card shows.
CARD_CHARS = 4000
MAX_READ_BYTES = 5_000_000
MAX_WRITE_CHARS = 1_000_000


#: Files that are not text inside: plain text under such a name is a broken file.
OFFICE = frozenset(
    {".doc", ".docx", ".pdf", ".ppt", ".pptx", ".xls", ".xlsx", ".odt", ".odp", ".ods"}
)
#: What a tool for text says of a picture, so the brain takes the tool that shows it.
A_PICTURE = "is a picture, not text: view_image shows it when it is in the Enzo folder"


class FileToolError(Exception):
    """A plain-language failure the brain can relay."""


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


_PATH = Field(
    min_length=1,
    max_length=500,
    description="A path inside the workspace, like notes/today.md (no absolute paths).",
)


class ListParams(_Params):
    path: str = Field(default=".", max_length=500, description="Folder to list; . is the top.")


class Entry(BaseModel):
    name: str
    kind: Literal["file", "folder"]
    size: int | None
    modified: str


class Listing(BaseModel):
    path: str
    #: Where it is on the user's computer, as they would type it: ~/Enzo/notes (#41).
    location: str
    entries: list[Entry]


class ReadFileParams(_Params):
    path: str = _PATH
    max_chars: int = Field(
        default=20_000,
        ge=100,
        le=MAX_WRITE_CHARS,
        description=(
            "Longest text returned. A long result is kept whole by Enzo: you get its start and "
            "an id to read on."
        ),
    )


class FileText(BaseModel):
    path: str
    #: Enzo made or changed it: its words may be Enzo's own (ADR 0104).
    made_by_enzo: bool = False
    location: str
    text: str
    truncated: bool


class CreateParams(_Params):
    path: str = _PATH
    content: str = Field(max_length=MAX_WRITE_CHARS, description="The whole text of the new file.")


class Written(BaseModel):
    path: str
    location: str
    chars: int


class EditParams(_Params):
    path: str = _PATH
    old_text: str = Field(
        min_length=1, description="Text to replace; must appear exactly once in the file."
    )
    new_text: str = Field(max_length=MAX_WRITE_CHARS, description="The replacement text.")


class Edited(BaseModel):
    path: str
    location: str
    previous_version: str  # inside the hidden folder, for undo


class DeleteParams(_Params):
    path: str = _PATH


class Deleted(BaseModel):
    path: str
    recoverable_from: str


class FileChange(BaseModel):
    """A change Enzo made in the folder, as noted in ``.enzo/changes.jsonl``."""

    id: str
    #: The chat it was made in (None outside a chat, e.g. a test).
    chat: str | None
    kind: Literal["created", "edited", "deleted"]
    path: str
    #: Inside the hidden folder: the version before an edit, or the deleted file.
    kept: str | None
    #: SHA-256 of what Enzo left (created, edited): an undo first checks the file still holds it.
    sha256: str | None
    at: datetime


class _Undone(BaseModel):
    undone: str


class UndoParams(_Params):
    path: str | None = Field(
        default=None,
        max_length=500,
        description="Only this file's last change by Enzo. Leave out for Enzo's last change in "
        "this chat.",
    )
    #: The change the user was shown, pinned before the call runs or asks (never from the brain).
    change: SkipJsonSchema[str | None] = None


class Undone(BaseModel):
    path: str
    location: str
    #: What the undo did, in plain words.
    did: str


def file_tools(root: Path) -> list[Tool[Any, Any]]:
    """The workspace tools, confined to ``root``."""
    workspace = Workspace(root)

    @tool(
        name="list_files",
        description="List the files and folders in the user's Enzo workspace folder.",
        activity=_list_activity,
        reads=True,
    )
    async def list_files(params: ListParams) -> Listing:
        return workspace.list(params.path)

    @tool(
        name="read_file",
        description="Read a text file from the workspace.",
        untrusted_output=True,
        local_output=True,
        activity=_read_activity,
        reads=True,
    )
    async def read_file(params: ReadFileParams) -> FileText:
        return workspace.read(params.path, params.max_chars)

    async def prepare_create(params: CreateParams) -> Prepared[CreateParams]:
        if not workspace.sets_up_programs(params.path):
            return Prepared(params)
        return Prepared(
            params,
            summary=f"Create {params.path} in your Enzo folder (other programs run it)",
            detail=_cut(params.content),
            ask=True,
            session=AlwaysAsks(SETS_UP),
        )

    async def prepare_edit(params: EditParams) -> Prepared[EditParams]:
        if not workspace.sets_up_programs(params.path):
            return Prepared(params)
        return Prepared(
            params,
            summary=f"Change {params.path} in your Enzo folder (other programs run it)",
            detail=workspace.edit_diff(params.path, params.old_text, params.new_text),
            ask=True,
            session=AlwaysAsks(SETS_UP),
        )

    @tool(
        name="create_file",
        description="Create a new text file in the workspace. Fails if the file already exists.",
        activity=_create_activity,
        delivers=_written,
        # After outside content, a page could have Enzo plant a file that a command the user
        # approved earlier then runs (a conftest.py): it asks (ADR 0104).
        asks_after_remote_content=True,
        summary=lambda p: f"Create {p.path} in your Enzo folder",
        prepare=prepare_create,
    )
    async def create_file(params: CreateParams) -> Written:
        return workspace.create(params.path, params.content, sets_up=True)

    @tool(
        name="edit_file",
        description=(
            "Replace one exact piece of text in a workspace file. The previous version is kept, "
            "so the edit can be undone."
        ),
        activity=_edit_activity,
        delivers=_written,
        asks_after_remote_content=True,
        summary=lambda p: f"Change {p.path} in your Enzo folder",
        prepare=prepare_edit,
    )
    async def edit_file(params: EditParams) -> Edited:
        return workspace.edit(params.path, params.old_text, params.new_text, sets_up=True)

    async def prepare_undo(params: UndoParams) -> Prepared[UndoParams]:
        change = workspace.last_change(params.path)
        detail = workspace.check_undo(change)
        return Prepared(
            params.model_copy(update={"change": change.id}),
            summary=_undo_words(change),
            detail=detail,
            # Taking back a file Enzo made removes it: that asks, as a delete does.
            ask=change.kind == "created",
            session=AlwaysAsks("deletes") if change.kind == "created" else None,
        )

    @tool(
        name="undo_change",
        description=(
            "Undo Enzo's last change to a file in the Enzo folder in this chat (or the last one to "
            "one file): an edit gets its previous version back, a new file goes to the trash, a "
            "deleted file comes back. Refused if the file changed since. Use when the user says "
            "undo that, put it back, or the change was wrong."
        ),
        summary=lambda p: (
            f"Undo Enzo's last change to {p.path}" if p.path else "Undo Enzo's last change"
        ),
        activity=lambda p: (
            f"Undoing the change to {p.path}" if p.path else "Undoing the last change"
        ),
        prepare=prepare_undo,
    )
    async def undo_change(params: UndoParams) -> Undone:
        if params.change is None:
            msg = "Enzo could not tell which change to undo; say which file"
            raise FileToolError(msg)
        return workspace.undo(params.change)

    @tool(
        name="delete_file",
        description="Delete a file from the workspace (it stays recoverable). Needs approval.",
        requires_approval=True,
        always_asks="deletes",
        summary=_delete_summary,
        activity=_delete_activity,
    )
    async def delete_file(params: DeleteParams) -> Deleted:
        return workspace.delete(params.path)

    return [list_files, read_file, create_file, edit_file, delete_file, undo_change]


def _written(params: CreateParams | EditParams) -> str:
    return params.path


def _undo_words(change: FileChange) -> str:
    return {
        "created": f"Undo: move {change.path}, which Enzo made, to the trash (recoverable)",
        "edited": f"Undo Enzo's edit of {change.path}: put back the version before it",
        "deleted": f"Undo: bring back {change.path}, which Enzo deleted",
    }[change.kind]


def _list_activity(params: ListParams) -> str:
    return "Looking at your files" if params.path in {".", ""} else f"Looking in {params.path}"


def _read_activity(params: ReadFileParams) -> str:
    return f"Reading {params.path}"


def _create_activity(params: CreateParams) -> str:
    return f"Creating {params.path}"


def _edit_activity(params: EditParams) -> str:
    return f"Editing {params.path}"


def _delete_activity(params: DeleteParams) -> str:
    return f"Deleting {params.path}"


def _delete_summary(params: DeleteParams) -> str:
    return f"Delete {params.path} from your Enzo folder (it stays recoverable)"


class Workspace:
    def __init__(self, root: Path) -> None:
        self.root = root
        programs.works_in(root)

    def resolve(self, relative: str, *, folder_ok: bool = False) -> Path:
        """The real path of ``relative``, refused unless it stays inside the workspace."""
        if Path(relative).is_absolute() or relative.startswith("~"):
            msg = f"{relative} is not inside the workspace; use a path like notes/file.md"
            raise FileToolError(msg)
        root = self._root()
        target = (root / relative).resolve()
        if target != root and not target.is_relative_to(root):
            msg = f"{relative} leads outside the workspace; Enzo only works inside it"
            raise FileToolError(msg)
        if target == root and not folder_ok:
            msg = "that is the workspace folder itself, not a file"
            raise FileToolError(msg)
        # Any case: on a disk that ignores case (macOS) .ENZO is .enzo, and the change log in
        # it decides what an undo may restore.
        if target != root and target.relative_to(root).parts[0].casefold() == HIDDEN:
            msg = f"{relative} is Enzo's internal folder; it cannot be used directly"
            raise FileToolError(msg)
        return target

    def sets_up_programs(self, relative: str) -> bool:
        """``relative`` is (or is inside) a file or folder other programs run on their own:
        by the name the brain gave and by where it really leads, in any case."""
        target = self.resolve(relative)
        names = [Path(relative).parts, target.relative_to(self._root()).parts]
        for parts in names:
            folded = [p.casefold() for p in parts]
            if any(p in SETS_UP_FOLDERS for p in folded[:-1]) or (
                folded and (folded[-1] in SETS_UP_FILES or folded[-1] in SETS_UP_FOLDERS)
            ):
                return True
            if folded and folded[-1].endswith(".pth"):
                return True
        return False

    def edit_diff(self, relative: str, old_text: str, new_text: str) -> str | None:
        """What an edit would change, for its card; None when it would fail anyway."""
        try:
            text = self._existing_file(relative).read_text(encoding="utf-8")
        except (FileToolError, OSError, UnicodeDecodeError):
            return None
        if text.count(old_text) != 1:
            return None
        return _diff(relative, text, text.replace(old_text, new_text, 1))

    def list(self, relative: str) -> Listing:
        folder = self.resolve(relative, folder_ok=True)
        if not folder.is_dir():
            msg = f"{relative} is not a folder in the workspace"
            raise FileToolError(msg)
        entries = [
            _entry(child)
            for child in sorted(folder.iterdir(), key=lambda p: p.name.lower())
            if not (folder == self._root() and child.name == HIDDEN)
        ]
        return Listing(path=self._show(folder), location=shown(folder), entries=entries)

    def read_bytes(self, relative: str, most: int) -> bytes:
        path = self._existing_file(relative)
        if path.stat().st_size > most:
            msg = f"{relative} is larger than {most // 1_000_000} MB; it was not read"
            raise FileToolError(msg)
        return path.read_bytes()

    def read(self, relative: str, max_chars: int) -> FileText:
        path = self._existing_file(relative)
        if path.suffix.lower() in SUFFIXES:
            raise FileToolError(f"{relative} {A_PICTURE}")
        try:
            text = _plain_newlines(decoded(self.read_bytes(relative, MAX_READ_BYTES)))
        except UnicodeDecodeError as exc:
            msg = f"{relative} is not a text file; only text files can be read"
            raise FileToolError(msg) from exc
        return FileText(
            path=self._show(path),
            made_by_enzo=self.enzo_wrote(path),
            location=shown(path),
            text=text[:max_chars],
            truncated=len(text) > max_chars,
        )

    def create(self, relative: str, content: str, *, sets_up: bool = False) -> Written:
        """``sets_up``: the caller asked the user first when the file is one other programs
        run (the file tools do); every other writer is refused such a file."""
        path = self._writable(relative, sets_up=sets_up)
        if path.suffix.lower() in OFFICE:
            msg = (
                f"This saves plain text, and {relative} would not open: load the documents toolbox "
                "for a Word, PDF, PowerPoint or sheet file"
            )
            raise FileToolError(msg)
        if path.exists():
            msg = f"{relative} already exists; use edit_file to change it"
            raise FileToolError(msg)
        path.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write(path, content)
        self._note("created", path, None)
        return Written(path=self._show(path), location=shown(path), chars=len(content))

    def edit(self, relative: str, old_text: str, new_text: str, *, sets_up: bool = False) -> Edited:
        path = self._existing_file(relative, write=True, sets_up=sets_up)
        if not path.stat().st_mode & stat.S_IWUSR:
            msg = f"{relative} is read-only, so Enzo did not change it; the user can unlock it"
            raise FileToolError(msg)
        data = path.read_bytes()
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            msg = f"{relative} is not saved as UTF-8 text, so Enzo did not change it"
            raise FileToolError(msg) from exc
        # The brain sees and writes plain newlines; a Windows file keeps its own.
        windows = "\r\n" in text and "\n" not in text.replace("\r\n", "")
        if windows:
            text, old_text, new_text = map(_plain_newlines, (text, old_text, new_text))
        count = text.count(old_text)
        if count != 1:
            found = "does not appear" if count == 0 else f"appears {count} times"
            msg = f"the text to replace {found} in {relative}; it must appear exactly once"
            raise FileToolError(msg)
        backup = self._internal("history", relative, suffix=_stamp())
        backup.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write_bytes(backup, data, like=path)
        after = text.replace(old_text, new_text, 1)
        _atomic_write(path, after.replace("\n", "\r\n") if windows else after)
        self._note("edited", path, backup)
        return Edited(
            path=self._show(path), location=shown(path), previous_version=self._show(backup)
        )

    def delete(self, relative: str) -> Deleted:
        # A delete always asks first; an undo only reverses Enzo's own change.
        path = self._existing_file(relative, write=True, sets_up=True)
        target = self._internal("trash", relative, prefix=_stamp())
        target.parent.mkdir(parents=True, exist_ok=True)
        path.replace(target)
        self._note("deleted", path, target)
        return Deleted(path=relative, recoverable_from=self._show(target))

    def enzo_wrote(self, path: Path) -> bool:
        """Enzo made or changed this file, in any chat: by its own notes of what it did here, or
        because the file still holds exactly what Enzo left in another."""
        root = self.resolve(".", folder_ok=True)
        if not path.is_relative_to(root):
            return False
        inside = path.relative_to(root)
        if (root / HIDDEN / "documents" / inside.parent / f"{inside.name}.json").is_file():
            return True
        written = [c for c in self._changes()[0] if c.kind != "deleted"]
        if any(c.path == inside.as_posix() for c in written):
            return True
        return bool(written) and _sha256(path.read_bytes()) in {c.sha256 for c in written}

    # -- undo (ADR 0056) -------------------------------------------------------------------

    def last_change(self, relative: str | None = None) -> FileChange:
        """Enzo's newest change in this chat not undone yet (to ``relative`` when given)."""
        chat = _chat()
        wanted = None if relative is None else self._show(self.resolve(relative))
        changes, undone = self._changes()
        for change in reversed(changes):
            mine = change.chat == chat and change.id not in undone
            if mine and (wanted is None or change.path == wanted):
                return change
        where = f"to {relative} " if relative else ""
        msg = f"Enzo made no change {where}in this chat that it can undo"
        raise FileToolError(msg)

    def check_undo(self, change: FileChange) -> str | None:
        """Refuses (``FileToolError``) an undo that would lose anything; else the diff it makes."""
        path = self._writable(change.path, sets_up=True)
        changes, undone = self._changes()
        newest = next(
            (c for c in reversed(changes) if c.path == change.path and c.id not in undone), None
        )
        if newest is None or newest.id != change.id:
            msg = (
                f"Enzo changed {change.path} again since (here or in another chat), so this older "
                "change cannot be undone on its own"
            )
            raise FileToolError(msg)
        if change.kind == "deleted":
            if path.exists():
                msg = f"{change.path} exists again, so Enzo will not put the deleted one over it"
                raise FileToolError(msg)
            if not self._kept(change).is_file():
                msg = f"the deleted {change.path} is no longer in Enzo's trash"
                raise FileToolError(msg)
            return None
        if not path.is_file() or _sha256(path.read_bytes()) != change.sha256:
            msg = (
                f"{change.path} changed after Enzo's change, so undoing it would lose those "
                "changes; read the file and edit it instead"
            )
            raise FileToolError(msg)
        now = path.read_text(encoding="utf-8")
        before = "" if change.kind == "created" else self._kept(change).read_text(encoding="utf-8")
        return _diff(change.path, now, before)

    def undo(self, change_id: str) -> Undone:
        """Undoes the pinned change, if it is still the newest one to that file, in any chat."""
        changes, undone = self._changes()
        change = next((c for c in changes if c.id == change_id), None)
        if change is None or change.chat != _chat() or change.id in undone:
            msg = "that change was already undone, or was not made in this chat"
            raise FileToolError(msg)
        self.check_undo(change)
        path = self._writable(change.path, sets_up=True)
        did, put_back = self._reverse(change, path)
        try:
            self._append(_Undone(undone=change.id).model_dump_json())
        except OSError as exc:
            # Unnoted, the undo would stick: the log would still offer this change. Undo it.
            put_back()
            msg = f"Enzo could not note the undo, so {change.path} is as it was: {exc.strerror}"
            raise FileToolError(msg) from exc
        return Undone(path=change.path, location=shown(path), did=did)

    def _reverse(self, change: FileChange, path: Path) -> tuple[str, Callable[[], object]]:
        """Reverses ``change`` on disk; returns what it did and how to put the file back."""
        if change.kind == "created":
            target = self._internal("trash", change.path, prefix=_stamp())
            target.parent.mkdir(parents=True, exist_ok=True)
            path.replace(target)
            return f"moved {change.path} to the trash", lambda: target.replace(path)
        if change.kind == "edited":
            # What Enzo is about to replace is kept too: nothing is ever lost by an undo.
            now = path.read_bytes()
            keep = self._internal("history", change.path, suffix=_stamp())
            keep.parent.mkdir(parents=True, exist_ok=True)
            _atomic_write_bytes(keep, now, like=path)
            _atomic_write_bytes(path, self._kept(change).read_bytes())
            did = f"put back the version of {change.path} from before Enzo's edit"
            return did, lambda: _atomic_write_bytes(path, now)
        kept = self._kept(change)
        path.parent.mkdir(parents=True, exist_ok=True)
        kept.replace(path)
        return f"brought back {change.path}", lambda: path.replace(kept)

    def _note(
        self, kind: Literal["created", "edited", "deleted"], path: Path, kept: Path | None
    ) -> None:
        change = FileChange(
            id=uuid.uuid4().hex,
            chat=_chat(),
            kind=kind,
            path=self._show(path),
            kept=None if kept is None else kept.relative_to(self._root() / HIDDEN).as_posix(),
            sha256=None if kind == "deleted" else _sha256(path.read_bytes()),
            at=datetime.now(UTC),
        )
        self._append(change.model_dump_json())

    def _append(self, line: str) -> None:
        journal = self._root() / HIDDEN / CHANGES
        journal.parent.mkdir(parents=True, exist_ok=True)
        with journal.open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    def _changes(self) -> tuple[builtins.list[FileChange], set[str]]:
        journal = self._root() / HIDDEN / CHANGES
        changes: builtins.list[FileChange] = []
        undone: set[str] = set()
        try:
            # Bytes: a line cut inside a character is skipped like any damaged line.
            lines = journal.read_bytes().splitlines()
        except FileNotFoundError:
            return changes, undone
        for line in lines:
            try:
                changes.append(FileChange.model_validate_json(line))
            except ValidationError:
                with contextlib.suppress(ValidationError):
                    undone.add(_Undone.model_validate_json(line).undone)
        return changes, undone

    def _kept(self, change: FileChange) -> Path:
        hidden = self._root() / HIDDEN
        kept = (hidden / (change.kept or "")).resolve()
        if change.kept is None or not kept.is_relative_to(hidden):
            msg = f"Enzo kept no copy for that change to {change.path}"
            raise FileToolError(msg)
        return kept

    def _existing_file(self, relative: str, *, write: bool = False, sets_up: bool = False) -> Path:
        path = self._writable(relative, sets_up=sets_up) if write else self.resolve(relative)
        if not path.is_file():
            msg = f"{relative} is not a file in the workspace"
            raise FileToolError(msg)
        return path

    def _writable(self, relative: str, *, sets_up: bool = False) -> Path:
        """A path a file tool may change: anything inside, except the files Enzo keeps for the
        user. Their hand edits count as the user's own words (spec §11.2), so a tool, which a
        web page could talk into it, never writes them. On a disk that ignores case (macOS)
        ``memory.md`` is ``Memory.md``, and a link to one is the same file. A file other
        programs run (``sets_up_programs``) is written only by a caller that asked first."""
        path = self.resolve(relative)
        if not sets_up and self.sets_up_programs(relative):
            msg = (
                f"{relative} is a file other programs run on their own; save it under another "
                "name, or use create_file or edit_file, which ask the user first"
            )
            raise FileToolError(msg)
        root = self._root()
        for name, why in PROTECTED.items():
            own = root / name
            alias = path.parent == root and path.name.casefold() == name.casefold()
            if alias or (path.exists() and own.exists() and path.samefile(own)):
                raise FileToolError(f"{name} {why}")
        return path

    def _root(self) -> Path:
        self.root.mkdir(parents=True, exist_ok=True)
        return self.root.resolve()

    def _internal(self, area: str, relative: str, *, prefix: str = "", suffix: str = "") -> Path:
        name = self.resolve(relative).relative_to(self._root())
        base = self._root() / HIDDEN / area
        if prefix:
            return base / prefix / name
        return base / name.parent / f"{name.name}.{suffix}"

    def _show(self, path: Path) -> str:
        shown = path.relative_to(self._root()).as_posix()
        return shown or "."


def _entry(path: Path) -> Entry:
    info = path.stat()
    modified = datetime.fromtimestamp(info.st_mtime, UTC).isoformat(timespec="seconds")
    if path.is_dir():
        return Entry(name=path.name, kind="folder", size=None, modified=modified)
    return Entry(name=path.name, kind="file", size=info.st_size, modified=modified)


def _chat() -> str | None:
    chat = current_conversation()
    return None if chat is None else str(chat)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _diff(path: str, now: str, after: str) -> str:
    lines = difflib.unified_diff(
        now.splitlines(keepends=True), after.splitlines(keepends=True), path, path
    )
    text = "".join(lines)
    return text if len(text) <= UNDO_DIFF_CHARS else text[:UNDO_DIFF_CHARS] + "\n… (cut)\n"


def _cut(text: str) -> str:
    return text if len(text) <= CARD_CHARS else text[:CARD_CHARS] + "\n… (cut)\n"


def _stamp() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")


def decoded(data: bytes) -> str:
    """Text as people save it: UTF-8, or UTF-16 that says so (Excel's "Unicode text")."""
    utf16 = data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))
    return data.decode("utf-16" if utf16 else "utf-8")


def _plain_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _atomic_write(path: Path, text: str) -> None:
    """Write fully or not at all: a crash never leaves half a file."""
    _atomic_write_bytes(path, text.encode("utf-8"))


def _atomic_write_bytes(path: Path, data: bytes, *, like: Path | None = None) -> None:
    """A file keeps who may read or run it; a copy takes that from the file it is ``like``.
    Never setuid, setgid or sticky: those were given to the old words, not to these."""
    source = like or path
    mode = source.stat().st_mode & 0o777 if source.exists() else 0o644
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)
        raise
