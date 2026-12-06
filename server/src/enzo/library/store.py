"""The Library: the documents, sheets, decks and web pages the user keeps (spec §10.2, ADR 0042).

Two ways in: every file Enzo delivers with a reply (ADR 0038) is kept here when the turn ends,
and the user can mark any other file in their Enzo folder (an app, or by asking Enzo; a document
dropped into a chat is kept the same way). The files stay where they are, in the Enzo folder: the
Library is a list over them, with each one's title, kind, where it came from, and its text for
search. Removing an item moves its file to the trash (``.enzo/trash``, recoverable), like
deleting a file in a chat.

A file moved or deleted outside Enzo is left out of the list until it is back.

Search finds an item by its words and, when search by meaning is on, by meaning too (ADR 0047):
the semantic index cuts each item's text into chunks, a file that changed (saved again in Word,
say) is read again, and every hit is checked against the file before it is used.
"""

import asyncio
import hashlib
import logging
import mimetypes
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from sqlalchemy import func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from enzo.documents.read import DocumentError, DocumentText, document_text
from enzo.paths import shown
from enzo.store.schema import Conversation, LibraryItemRow
from enzo.tools.files import FileToolError, Workspace

if TYPE_CHECKING:
    from enzo.semantic.index import SemanticIndex

log = logging.getLogger(__name__)

type Kind = Literal["document", "sheet", "deck", "web_page", "other"]
type Origin = Literal["delivered", "marked"]

KINDS: dict[str, Kind] = {
    **dict.fromkeys(
        (".md", ".markdown", ".txt", ".pdf", ".docx", ".doc", ".rtf", ".odt", ".pages"), "document"
    ),
    **dict.fromkeys((".csv", ".tsv", ".xlsx", ".xls", ".ods", ".numbers"), "sheet"),
    **dict.fromkeys((".pptx", ".ppt", ".key", ".odp"), "deck"),
    **dict.fromkeys((".html", ".htm"), "web_page"),
}
#: How much of a file's text is kept for search: about what the index cuts into chunks (200
#: pieces of 800 characters, ``semantic.chunking.STORED_PIECES``).
SEARCH_CHARS = 160_000
#: Reciprocal rank fusion of words and meaning, as in ``semantic.index``.
_RRF_K = 60
#: Chunks looked at by meaning for one Library search.
_NEAR = 24
_HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*#*\s*$", re.MULTILINE)


class LibraryError(Exception):
    """A plain-language reason a file cannot be kept, found or removed."""


@dataclass(frozen=True, slots=True)
class LibraryItem:
    id: int
    #: Inside the Enzo folder, like ``trip/plan.md``: what ``GET /files/…`` takes.
    path: str
    title: str
    kind: Kind
    origin: Origin
    #: The chat it was made in, and that chat's title, when it still exists.
    conversation_id: uuid.UUID | None
    chat: str | None
    created_at: datetime
    updated_at: datetime
    #: Where it is on the user's computer, as they type it: ``~/Enzo/trip/plan.md``.
    location: str
    bytes: int
    media_type: str


@dataclass(frozen=True, slots=True)
class Found:
    """What a Library search found, and how it searched."""

    items: list[LibraryItem]
    #: Searched by meaning as well as by words (False: by words only).
    by_meaning: bool


@dataclass(frozen=True, slots=True)
class Shelf:
    """A Library item as a search hit names it, checked against its file just now."""

    title: str
    path: str
    location: str
    kind: Kind


def kind_of(path: str) -> Kind:
    return KINDS.get(Path(path).suffix.lower(), "other")


class Library:
    def __init__(
        self, engine: AsyncEngine, workspace: Path, *, index: "SemanticIndex | None" = None
    ) -> None:
        self._sessions = async_sessionmaker(engine, expire_on_commit=False)
        self.workspace = Workspace(workspace)
        self.index = index
        if index is not None:
            index.library = self  # its documents are found by meaning too

    async def keep(
        self, path: str, *, origin: Origin, conversation_id: uuid.UUID | None = None
    ) -> LibraryItem:
        """Keep the file at ``path`` (inside the Enzo folder). Keeping it again refreshes its
        title and text; a file the user marked stays marked."""
        real = self._file(path)
        relative = real.relative_to(self.workspace.resolve(".", folder_ok=True)).as_posix()
        read, digest, stamp = await asyncio.to_thread(_read_file, real)
        values = {
            "path": relative,
            "title": _title(read, real),
            "kind": kind_of(relative),
            "origin": origin,
            "conversation_id": conversation_id,
            "text": _kept_text(read),
            "file_digest": digest,
            "file_stamp": stamp,
        }
        statement = insert(LibraryItemRow).values(**values)
        upsert = statement.on_conflict_do_update(
            index_elements=[LibraryItemRow.path],
            index_where=LibraryItemRow.removed_at.is_(None),
            set_={
                "title": statement.excluded.title,
                "kind": statement.excluded.kind,
                "text": statement.excluded.text,
                "file_digest": statement.excluded.file_digest,
                "file_stamp": statement.excluded.file_stamp,
                "updated_at": datetime.now(UTC),
                # Marked by the user wins: it stays theirs, whoever kept it first.
                "origin": text(
                    "CASE WHEN library_items.origin = 'marked' THEN 'marked' "
                    "ELSE excluded.origin END"
                ),
                "conversation_id": text(
                    "coalesce(library_items.conversation_id, excluded.conversation_id)"
                ),
            },
        ).returning(LibraryItemRow.id)
        async with self._sessions.begin() as session:
            item_id = (await session.execute(upsert)).scalar_one()
        found = await self.get(item_id)
        if found is None:  # its file went away while it was being kept
            msg = f"{path} is not a file in your Enzo folder"
            raise LibraryError(msg)
        self._wake()  # its text is indexed soon
        return found

    async def paths(self) -> set[str]:
        """The paths of every kept file, also those missing now (hidden until they are back),
        casefolded: a place a new file must not take (macOS volumes ignore case)."""
        async with self._sessions() as session:
            found = await session.scalars(
                select(LibraryItemRow.path).where(LibraryItemRow.removed_at.is_(None))
            )
            return {p.casefold() for p in found}

    async def delivered(self, conversation_id: uuid.UUID, paths: Sequence[str]) -> None:
        """Files a turn delivered (ADR 0038) join the Library. A file that cannot be kept is
        logged, never fatal: the reply has it either way."""
        for path in paths:
            try:
                await self.keep(path, origin="delivered", conversation_id=conversation_id)
            except (LibraryError, OSError):
                log.warning("library.not_kept", extra={"path": path})

    async def items(
        self, query: str | None = None, kind: Kind | None = None, limit: int = 200
    ) -> list[LibraryItem]:
        """What the Library holds: newest first, or best match first for ``query``."""
        return (await self.search(query, kind, limit)).items

    async def search(
        self, query: str | None = None, kind: Kind | None = None, limit: int = 200
    ) -> Found:
        """What the Library holds, newest first. With ``query``: the items whose title, place or
        text has every word (word starts count: "bud" finds "budget") and, when search by
        meaning is on, the items whose text is about it in other words; an item found both ways
        comes first (reciprocal rank fusion, ADR 0047)."""
        words = _words(query)
        by_meaning = self.index is not None and self.index.by_meaning
        if not words:
            return Found(await self._listed(None, kind, limit), by_meaning)
        by_words = await self._by_words(words, kind, limit)
        near = await self._by_meaning(query or "", kind) if by_meaning else []
        score: dict[int, float] = {}
        for ranked in (by_words, near):
            for rank, item_id in enumerate(ranked):
                score[item_id] = score.get(item_id, 0.0) + 1 / (_RRF_K + rank + 1)
        order = sorted(score, key=lambda i: -score[i])[:limit]  # stable: words break ties
        found = {item.id: item for item in await self._listed(order, kind, limit)}
        return Found([found[i] for i in order if i in found], by_meaning)

    async def _listed(
        self, ids: Sequence[int] | None, kind: Kind | None, limit: int
    ) -> list[LibraryItem]:
        q = select(LibraryItemRow, Conversation.title).outerjoin(
            Conversation, Conversation.id == LibraryItemRow.conversation_id
        )
        q = q.where(LibraryItemRow.removed_at.is_(None))
        if ids is not None:
            q = q.where(LibraryItemRow.id.in_(list(ids)))
        if kind is not None:
            q = q.where(LibraryItemRow.kind == kind)
        q = q.order_by(LibraryItemRow.updated_at.desc(), LibraryItemRow.id.desc()).limit(limit)
        async with self._sessions() as session:
            rows = (await session.execute(q)).all()
        return [item for row, chat in rows if (item := self._item(row, chat)) is not None]

    async def _by_words(self, words: list[str], kind: Kind | None, limit: int) -> list[int]:
        """Items holding every word (or naming them in their place), best match first."""
        tsq = text("to_tsquery('english', :prefix)")
        q = select(LibraryItemRow.id).where(
            LibraryItemRow.removed_at.is_(None),
            or_(
                LibraryItemRow.search.op("@@")(tsq),
                *[LibraryItemRow.path.ilike(f"%{w}%") for w in words],
            ),
        )
        if kind is not None:
            q = q.where(LibraryItemRow.kind == kind)
        q = (
            q.order_by(
                func.ts_rank_cd(LibraryItemRow.search, tsq).desc(),
                LibraryItemRow.updated_at.desc(),
                LibraryItemRow.id.desc(),
            )
            .limit(limit)
            .params(prefix=" & ".join(f"'{w}':*" for w in words))
        )
        async with self._sessions() as session:
            return list(await session.scalars(q))

    async def _by_meaning(self, query: str, kind: Kind | None) -> list[int]:
        """Items whose text is about ``query`` by meaning, closest first, each hit checked
        against its file by the index. A list asks as much closeness as recall asks of past
        chats: it should not fill up with loosely related files."""
        index = self.index
        if index is None:
            return []
        floor = index.embedder.tuning.chat_floor
        hits = await index.find(
            query, sources={"library"}, limit=_NEAR, mode="search", by_meaning_only=True
        )
        found: list[int] = []
        for hit in hits:
            if hit.library_id is None or hit.similarity is None or hit.similarity < floor:
                continue
            if kind is not None and hit.shelf is not None and hit.shelf.kind != kind:
                continue
            if hit.library_id not in found:
                found.append(hit.library_id)
        return found

    async def get(self, item_id: int) -> LibraryItem | None:
        """The item, if it is in the Library and its file is still there."""
        q = (
            select(LibraryItemRow, Conversation.title)
            .outerjoin(Conversation, Conversation.id == LibraryItemRow.conversation_id)
            .where(LibraryItemRow.id == item_id, LibraryItemRow.removed_at.is_(None))
        )
        async with self._sessions() as session:
            row = (await session.execute(q)).first()
        return self._item(row[0], row[1]) if row else None

    async def text(self, item_id: int) -> tuple[LibraryItem, DocumentText]:
        """An item and its text as it is now, to read it in an app."""
        item = await self._require(item_id)
        try:
            read = await asyncio.to_thread(document_text, self._file(item.path))
        except DocumentError as exc:
            raise LibraryError(str(exc)) from exc
        return item, read

    async def remove(self, item_id: int) -> LibraryItem:
        """Out of the Library, and its file to the trash (recoverable from ``.enzo/trash``)."""
        item = await self._require(item_id)
        try:
            self.workspace.delete(item.path)
        except FileToolError as exc:
            raise LibraryError(str(exc)) from exc
        async with self._sessions.begin() as session:
            await session.execute(
                update(LibraryItemRow)
                .where(LibraryItemRow.id == item_id)
                .values(removed_at=datetime.now(UTC))
            )
        self._wake()  # its chunks go with it
        return item

    # -- for the semantic index (ADR 0047) ----------------------------------------------------

    async def refresh(self) -> int:
        """Read again the files that changed since their text was kept (saved again in Word,
        say). A new size or time is checked against the file's SHA-256; only a file whose bytes
        changed is read again. A file that is gone is left as it is (hidden until it is back).
        Returns how many items have new text."""
        async with self._sessions() as session:
            rows = (
                await session.execute(
                    select(
                        LibraryItemRow.id,
                        LibraryItemRow.path,
                        LibraryItemRow.file_stamp,
                        LibraryItemRow.file_digest,
                    ).where(LibraryItemRow.removed_at.is_(None))
                )
            ).all()
        changed = 0
        for item_id, path, stamp, digest in rows:
            real = self._here(path)
            if real is None:
                continue
            now = await asyncio.to_thread(_stamp, real)
            if now is None or now == stamp:
                continue
            values: dict[str, Any]
            if await asyncio.to_thread(_digest, real) == digest:
                values = {"file_stamp": now}  # touched, not changed
            else:
                read, new_digest, new_stamp = await asyncio.to_thread(_read_file, real)
                values = {
                    "title": _title(read, real),
                    "text": _kept_text(read),
                    "file_digest": new_digest,
                    "file_stamp": new_stamp,
                    "updated_at": datetime.now(UTC),
                }
                changed += 1
            async with self._sessions.begin() as session:
                await session.execute(
                    update(LibraryItemRow)
                    .where(LibraryItemRow.id == item_id, LibraryItemRow.removed_at.is_(None))
                    .values(**values)
                )
        if changed:
            log.info("library.reread", extra={"items": changed})
        return changed

    async def check(self, item_id: int, start: int, words: str) -> Shelf | None:
        """§6.3 step 5 for a document: the item is still in the Library, its file is still the
        one its text was read from (the same bytes), and that text still holds ``words`` at
        ``start``. None when any of that no longer holds."""
        async with self._sessions() as session:
            row = await session.get(LibraryItemRow, item_id)
        if row is None or row.removed_at is not None:
            return None
        if row.text[start : start + len(words)] != words:
            return None
        real = self._here(row.path)
        if real is None:
            return None
        stamp = await asyncio.to_thread(_stamp, real)
        if stamp != row.file_stamp and await asyncio.to_thread(_digest, real) != row.file_digest:
            self._wake()  # changed since it was read: read again soon
            return None
        kind: Kind = row.kind  # type: ignore[assignment]  # enforced by a CHECK
        return Shelf(title=row.title, path=row.path, location=shown(real), kind=kind)

    def _here(self, path: str) -> Path | None:
        try:
            real = self.workspace.resolve(path)
        except FileToolError:
            return None
        return real if real.is_file() else None

    def _wake(self) -> None:
        if self.index is not None:
            self.index.wake()

    async def _require(self, item_id: int) -> LibraryItem:
        item = await self.get(item_id)
        if item is None:
            msg = f"There is no item #{item_id} in your Library."
            raise LibraryError(msg)
        return item

    def _file(self, path: str) -> Path:
        try:
            real = self.workspace.resolve(path)
        except FileToolError as exc:
            raise LibraryError(str(exc)) from exc
        if not real.is_file():
            msg = f"{path} is not a file in your Enzo folder"
            raise LibraryError(msg)
        return real

    def _item(self, row: LibraryItemRow, chat: str | None) -> LibraryItem | None:
        try:
            real = self.workspace.resolve(row.path)
            info = real.stat()
        except (FileToolError, OSError):
            return None  # moved or deleted outside Enzo: left out until it is back
        if not real.is_file():
            return None
        kind: Kind = row.kind  # type: ignore[assignment]  # enforced by a CHECK
        origin: Origin = row.origin  # type: ignore[assignment]  # enforced by a CHECK
        return LibraryItem(
            id=row.id,
            path=row.path,
            title=row.title,
            kind=kind,
            origin=origin,
            conversation_id=row.conversation_id,
            chat=chat,
            created_at=row.created_at,
            updated_at=row.updated_at,
            location=shown(real),
            bytes=info.st_size,
            media_type=mimetypes.guess_type(real.name)[0] or "application/octet-stream",
        )


def _read(path: Path) -> DocumentText | None:
    try:
        return document_text(path)
    except DocumentError:
        return None  # kept all the same: found by its name and title


def _read_file(path: Path) -> tuple[DocumentText | None, str | None, str | None]:
    """Its text, and the fingerprint of the bytes it was read from. The fingerprint is taken
    first: a file saved again while it is read then looks changed, and is read again later."""
    stamp, digest = _stamp(path), _digest(path)
    return _read(path), digest, stamp


def _kept_text(read: DocumentText | None) -> str:
    return (read.text if read else "")[:SEARCH_CHARS].replace("\x00", "")


def _stamp(path: Path) -> str | None:
    """Size and modification time: while both stay the same, the file is taken as unchanged."""
    try:
        info = path.stat()
    except OSError:
        return None
    return f"{info.st_size}:{info.st_mtime_ns}"


def _digest(path: Path) -> str | None:
    try:
        with path.open("rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest()
    except OSError:
        return None


def _title(read: DocumentText | None, path: Path) -> str:
    """Its own title, else a Markdown file's first heading, else its file name."""
    if read is not None and read.title:
        return read.title[:200]
    if read is not None and path.suffix.lower() in {".md", ".markdown"}:
        heading = _HEADING.search(read.text)
        if heading:
            return " ".join(heading.group(1).split())[:200]
    return path.name


def _words(query: str | None) -> list[str]:
    """Search words, letters and digits only (nothing that means something to tsquery)."""
    return [w.lower() for w in re.findall(r"\w+", query or "")][:8]
