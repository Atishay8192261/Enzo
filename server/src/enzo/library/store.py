"""The Library: the documents, sheets, decks and web pages the user keeps (spec §10.2, ADR 0042).

Two ways in: every file Enzo delivers with a reply (ADR 0038) is kept here when the turn ends,
and the user can mark any other file in their Enzo folder (an app, or by asking Enzo). The files
stay where they are, in the Enzo folder: the Library is a list over them, with each one's title,
kind, where it came from, and its text for search. Removing an item moves its file to the trash
(``.enzo/trash``, recoverable), like deleting a file in a chat.

A file moved or deleted outside Enzo is left out of the list until it is back.
"""

import asyncio
import logging
import mimetypes
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from sqlalchemy import or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from enzo.documents.read import DocumentError, DocumentText, document_text
from enzo.paths import shown
from enzo.store.schema import Conversation, LibraryItemRow
from enzo.tools.files import FileToolError, Workspace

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
#: How much of a file's text is kept for search.
SEARCH_CHARS = 50_000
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


def kind_of(path: str) -> Kind:
    return KINDS.get(Path(path).suffix.lower(), "other")


class Library:
    def __init__(self, engine: AsyncEngine, workspace: Path) -> None:
        self._sessions = async_sessionmaker(engine, expire_on_commit=False)
        self.workspace = Workspace(workspace)

    async def keep(
        self, path: str, *, origin: Origin, conversation_id: uuid.UUID | None = None
    ) -> LibraryItem:
        """Keep the file at ``path`` (inside the Enzo folder). Keeping it again refreshes its
        title and text; a file the user marked stays marked."""
        real = self._file(path)
        relative = real.relative_to(self.workspace.resolve(".", folder_ok=True)).as_posix()
        read = await asyncio.to_thread(_read, real)
        title = _title(read, real)
        values = {
            "path": relative,
            "title": title,
            "kind": kind_of(relative),
            "origin": origin,
            "conversation_id": conversation_id,
            "text": (read.text if read else "")[:SEARCH_CHARS].replace("\x00", ""),
        }
        statement = insert(LibraryItemRow).values(**values)
        upsert = statement.on_conflict_do_update(
            index_elements=[LibraryItemRow.path],
            index_where=LibraryItemRow.removed_at.is_(None),
            set_={
                "title": statement.excluded.title,
                "kind": statement.excluded.kind,
                "text": statement.excluded.text,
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
        return found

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
        """What the Library holds, newest first; ``query``: those whose title, place or text
        has every word (word starts count: "bud" finds "budget")."""
        q = select(LibraryItemRow, Conversation.title).outerjoin(
            Conversation, Conversation.id == LibraryItemRow.conversation_id
        )
        q = q.where(LibraryItemRow.removed_at.is_(None))
        if kind is not None:
            q = q.where(LibraryItemRow.kind == kind)
        words = _words(query)
        if words:
            prefix = " & ".join(f"'{w}':*" for w in words)
            q = q.where(
                or_(
                    LibraryItemRow.search.op("@@")(text("to_tsquery('english', :prefix)")),
                    *[LibraryItemRow.path.ilike(f"%{w}%") for w in words],
                )
            ).params(prefix=prefix)
        q = q.order_by(LibraryItemRow.updated_at.desc(), LibraryItemRow.id.desc()).limit(limit)
        async with self._sessions() as session:
            rows = (await session.execute(q)).all()
        return [item for row, chat in rows if (item := self._item(row, chat)) is not None]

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
        return item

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
