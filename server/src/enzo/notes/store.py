import asyncio
import hashlib
import os
import stat
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from enzo.coding.projects import ProjectError, check_folder, secret_file
from enzo.paths import shown
from enzo.store.schema import NoteFileRow, NoteFolderRow

NOTE_EXTENSIONS = {".md", ".markdown", ".txt"}
MAX_NOTE_BYTES = 256_000
_DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


class NotesError(Exception):
    """A reason a folder cannot be added to notes."""


@dataclass(frozen=True, slots=True)
class Folder:
    id: int
    path: Path


@dataclass(frozen=True, slots=True)
class NoteSource:
    path: str
    line: int


@dataclass(frozen=True, slots=True)
class _Snapshot:
    stamp: str
    digest: str
    text: str


class Notes:
    def __init__(self, engine: AsyncEngine, *, private: Sequence[Path] = ()) -> None:
        self._sessions = async_sessionmaker(engine, expire_on_commit=False)
        self._private = tuple(private)

    def _checked_folder(self, raw: str) -> Path:
        try:
            folder = check_folder(raw, own=self._private)
        except (OSError, ProjectError) as exc:
            raise NotesError(str(exc)) from exc
        given = Path(os.path.abspath(Path(raw.strip()).expanduser()))
        if folder != given or not _allowed_parts(folder.parts[1:]):
            msg = "Choose a notes folder without links, hidden folders or credential folders."
            raise NotesError(msg)
        return folder

    async def grant(self, raw: str) -> Folder:
        folder = await asyncio.to_thread(self._checked_folder, raw)
        statement = insert(NoteFolderRow).values(path=str(folder))
        upsert = statement.on_conflict_do_update(
            index_elements=[NoteFolderRow.path], set_={"path": statement.excluded.path}
        ).returning(NoteFolderRow.id)
        async with self._sessions.begin() as session:
            return Folder((await session.execute(upsert)).scalar_one(), folder)

    async def folders(self) -> list[Folder]:
        async with self._sessions() as session:
            rows = await session.scalars(select(NoteFolderRow).order_by(NoteFolderRow.id))
            return [Folder(row.id, Path(row.path)) for row in rows]

    async def revoke(self, folder_id: int) -> bool:
        async with self._sessions.begin() as session:
            result = await session.execute(
                delete(NoteFolderRow)
                .where(NoteFolderRow.id == folder_id)
                .returning(NoteFolderRow.id)
            )
            return result.scalar_one_or_none() is not None

    async def refresh(self) -> int:
        changed = 0
        for folder in await self.folders():
            changed += await self._refresh_folder(folder)
        return changed

    async def _refresh_folder(self, folder: Folder) -> int:
        async with self._sessions.begin() as session:
            # Revocation and concurrent scans take the same folder lock.
            granted = await session.scalar(
                select(NoteFolderRow.id).where(NoteFolderRow.id == folder.id).with_for_update()
            )
            if granted is None:
                return 0
            existing = {
                row.path: row
                for row in await session.scalars(
                    select(NoteFileRow).where(NoteFileRow.folder_id == folder.id)
                )
            }
            files = await asyncio.to_thread(
                self._scan, folder.path, {path: row.file_stamp for path, row in existing.items()}
            )
            changed = 0
            now = datetime.now(UTC)
            for path, snapshot in files.items():
                if snapshot is None:
                    continue
                row = existing.get(path)
                if row is None:
                    session.add(
                        NoteFileRow(
                            folder_id=folder.id,
                            path=path,
                            text=snapshot.text,
                            file_stamp=snapshot.stamp,
                            file_digest=snapshot.digest,
                            updated_at=now,
                        )
                    )
                    changed += 1
                else:
                    row.file_stamp = snapshot.stamp
                    if row.file_digest != snapshot.digest:
                        row.file_digest = snapshot.digest
                        row.text = snapshot.text
                        row.updated_at = now
                        row.indexed_at = None
                        changed += 1
            for missing in existing.keys() - files.keys():
                await session.delete(existing[missing])
            return changed

    async def check(self, note_id: int, start: int, excerpt: str) -> NoteSource | None:
        if start < 0 or not excerpt:
            return None
        async with self._sessions.begin() as session:
            found = (
                await session.execute(
                    select(NoteFileRow, NoteFolderRow.path)
                    .join(NoteFolderRow, NoteFolderRow.id == NoteFileRow.folder_id)
                    .where(NoteFileRow.id == note_id)
                    .with_for_update(read=True, of=NoteFolderRow)
                )
            ).first()
            if found is None:
                return None
            row, root = found
            note = Path(row.path)
            live = await asyncio.to_thread(self._current, root, note)
            if (
                live is None
                or live.digest != row.file_digest
                or live.text[start : start + len(excerpt)] != excerpt
            ):
                return None
            return NoteSource(shown(Path(root) / note), live.text.count("\n", 0, start) + 1)

    def _scan(self, folder: Path, known: dict[str, str]) -> dict[str, _Snapshot | None]:
        found: dict[str, _Snapshot | None] = {}
        try:
            root = self._checked_folder(str(folder))
            with _directory(root) as root_fd:
                for path, directories, files, fd in os.fwalk(".", dir_fd=root_fd):
                    directories[:] = [name for name in directories if _allowed_parts((name,))]
                    for name in files:
                        note = Path(path) / name
                        if not _allowed_note(note):
                            continue
                        key = note.as_posix()
                        stamp = _file_stamp(fd, name)
                        if stamp is not None and stamp == known.get(key):
                            found[key] = None
                        elif stamp is not None and (snapshot := _read(fd, name)) is not None:
                            found[key] = snapshot
        except (NotesError, OSError):
            return {}
        return found

    def _current(self, root: str, note: Path) -> _Snapshot | None:
        if not _allowed_note(note):
            return None
        try:
            folder = self._checked_folder(root)
            with _directory(folder / note.parent) as fd:
                return _read(fd, note.name)
        except (NotesError, OSError):
            return None


def _allowed_parts(parts: Sequence[str]) -> bool:
    return all(
        not part.startswith(".")
        and not secret_file(part)
        and all(not 0xD800 <= ord(ch) <= 0xDFFF for ch in part)
        for part in parts
    )


def _allowed_note(path: Path) -> bool:
    return (
        not path.is_absolute()
        and path.suffix.lower() in NOTE_EXTENSIONS
        and _allowed_parts(path.parts)
    )


@contextmanager
def _directory(path: Path) -> Iterator[int]:
    # Open each directory without following a link, even if it was just swapped.
    fd = os.open(path.anchor, _DIRECTORY_FLAGS)
    try:
        for part in path.parts[1:]:
            child = os.open(part, _DIRECTORY_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def _stamp(info: os.stat_result) -> str | None:
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_NOTE_BYTES:
        return None
    return f"{info.st_dev}:{info.st_ino}:{info.st_size}:{info.st_mtime_ns}:{info.st_ctime_ns}"


def _file_stamp(fd: int, name: str) -> str | None:
    try:
        return _stamp(os.stat(name, dir_fd=fd, follow_symlinks=False))
    except OSError:
        return None


def _read(fd: int, name: str) -> _Snapshot | None:
    try:
        entry = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        with os.fdopen(entry, "rb") as file:
            stamp = _stamp(os.fstat(entry))
            if stamp is None:
                return None
            raw = file.read(MAX_NOTE_BYTES + 1)
            if len(raw) > MAX_NOTE_BYTES or stamp != _stamp(os.fstat(entry)):
                return None
        encoding = "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
        words = raw.decode(encoding)
        if "\x00" in words:
            return None
    except (OSError, UnicodeError):
        return None
    return _Snapshot(
        stamp, hashlib.sha256(raw).hexdigest(), words.replace("\r\n", "\n").replace("\r", "\n")
    )
