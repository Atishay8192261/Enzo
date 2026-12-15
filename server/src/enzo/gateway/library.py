"""``/library``: what the user keeps (spec §10.2), and ``POST /documents``: a document the user
drops in (spec §7.2.2 Documents). ADR 0042.

- ``GET /library?q=&kind=``: the items, newest first; ``q`` searches titles, places and text,
  by words and (when it is on) by meaning, best match first.
- ``POST /library`` ``{"path": …}``: the user marks a file in their Enzo folder to keep.
- ``GET /library/{id}/text``: an item's text as it is now, to read it in an app.
- ``DELETE /library/{id}``: out of the Library, its file to the trash (recoverable).
- ``POST /documents``: the file itself as the body (its name in ``x-enzo-file-name``); saved
  in the Enzo folder under ``Documents/``, where Enzo reads it when the message names it, and
  kept in the Library (found later by words and meaning, ADR 0047). A recording is saved there
  too, to be turned into text on a card (ADR 0078); its transcript joins the Library, not the
  sound.
  Downloads go through ``GET /files/{path}`` (always an attachment, ADR 0038).
"""

import contextlib
import os
import re
import tempfile
import uuid
from datetime import datetime
from pathlib import Path
from typing import Annotated
from urllib.parse import unquote

from fastapi import APIRouter, Header, HTTPException, Request, params
from pydantic import BaseModel, ConfigDict, Field

from enzo.agent.delivery import FileOut, file_out
from enzo.documents.read import MAX_DOCUMENT_BYTES, READERS
from enzo.gateway.conversations import ServiceDep
from enzo.library import Library, LibraryError, LibraryItem
from enzo.library.store import Kind
from enzo.paths import shown
from enzo.recordings.tools import AUDIO
from enzo.tools.files import Workspace

#: Where documents the user drops in are saved, inside the Enzo folder.
DROPPED = "Documents"
#: The biggest recording that can be dropped in: three hours of CD-quality WAV is 1.9 GB.
MAX_RECORDING_BYTES = 2_000_000_000
#: The most text an app is sent to show (the file itself is always there to save).
MAX_SHOWN_CHARS = 200_000


class ItemOut(BaseModel):
    id: int
    path: str
    title: str
    #: document, sheet, deck, web_page or other.
    kind: str
    #: delivered (Enzo made it in a chat) or marked (the user kept it).
    origin: str
    conversation_id: uuid.UUID | None
    #: The chat it was made in, when it still exists.
    chat: str | None
    created_at: datetime
    updated_at: datetime
    location: str
    bytes: int
    media_type: str


class LibraryOut(BaseModel):
    items: list[ItemOut]
    #: The Enzo folder, as the user types it: ~/Enzo.
    folder: str
    #: A search found items by meaning as well as by words; False: by words only (search by
    #: meaning is off, or still getting ready). ADR 0047.
    by_meaning: bool = False


class Mark(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1, max_length=500)


class ItemText(BaseModel):
    item: ItemOut
    text: str
    #: The text was longer than an app is sent; the file has all of it.
    truncated: bool
    pages: int | None


def item_out(item: LibraryItem) -> ItemOut:
    return ItemOut(
        id=item.id,
        path=item.path,
        title=item.title,
        kind=item.kind,
        origin=item.origin,
        conversation_id=item.conversation_id,
        chat=item.chat,
        created_at=item.created_at,
        updated_at=item.updated_at,
        location=item.location,
        bytes=item.bytes,
        media_type=item.media_type,
    )


def library_routes(auth: params.Depends) -> APIRouter:
    router = APIRouter(dependencies=[auth])

    @router.get("/library")
    async def items(s: ServiceDep, q: str | None = None, kind: Kind | None = None) -> LibraryOut:
        library = _library(s.library)
        found = await library.search(q, kind)
        root = library.workspace.resolve(".", folder_ok=True)
        return LibraryOut(
            items=[item_out(i) for i in found.items],
            folder=shown(root),
            by_meaning=found.by_meaning,
        )

    @router.post("/library", status_code=201)
    async def mark(body: Mark, s: ServiceDep) -> ItemOut:
        try:
            return item_out(await _library(s.library).keep(body.path, origin="marked"))
        except LibraryError as exc:
            raise HTTPException(404, str(exc)) from exc

    @router.get("/library/{item_id}/text")
    async def read(item_id: int, s: ServiceDep) -> ItemText:
        try:
            item, doc = await _library(s.library).text(item_id)
        except LibraryError as exc:
            raise HTTPException(404, str(exc)) from exc
        return ItemText(
            item=item_out(item),
            text=doc.text[:MAX_SHOWN_CHARS],
            truncated=len(doc.text) > MAX_SHOWN_CHARS,
            pages=doc.pages,
        )

    @router.delete("/library/{item_id}")
    async def remove(item_id: int, s: ServiceDep) -> ItemOut:
        try:
            return item_out(await _library(s.library).remove(item_id))
        except LibraryError as exc:
            raise HTTPException(404, str(exc)) from exc

    @router.post("/documents", status_code=201)
    async def drop(
        request: Request,
        s: ServiceDep,
        x_enzo_file_name: Annotated[str, Header(min_length=1, max_length=1000)],
        temporary: bool = False,
    ) -> FileOut:
        """A document the user drops in, saved in their Enzo folder for Enzo to read.
        ``temporary``: dropped in a temporary chat (ADR 0065), so not kept in the Library."""
        library = _library(s.library)
        name = safe_name(unquote(x_enzo_file_name))
        recording = Path(name).suffix.lower() in AUDIO
        if Path(name).suffix.lower() not in READERS and not recording:
            kinds = ", ".join(sorted({*READERS, *AUDIO}))
            raise HTTPException(415, f"Enzo reads {kinds} files; {name} is not one of them.")
        # A temporary drop never takes a hidden Library file's place: that entry would come
        # back holding this file (ADR 0065).
        reserved = await library.paths() if temporary else set()
        folder = library.workspace.resolve(DROPPED)
        folder.mkdir(parents=True, exist_ok=True)
        part = await _receive(
            request, folder, MAX_RECORDING_BYTES if recording else MAX_DOCUMENT_BYTES
        )
        try:
            target = _publish(library.workspace, f"{DROPPED}/{name}", reserved, part)
        finally:
            part.unlink(missing_ok=True)
        dropped = file_out(target, library.workspace)
        if temporary or recording:  # a recording's transcript is what the Library keeps
            return dropped
        # Kept in the Library, as the user's own: found later by its words and its meaning.
        with contextlib.suppress(LibraryError):
            await library.keep(dropped.path, origin="marked")
        return dropped

    return router


def _library(library: Library | None) -> Library:
    if library is None:
        raise HTTPException(503, "The Library is not set up in this Enzo.")
    return library


def safe_name(name: str) -> str:
    """A dropped file's own name, made safe to save: no folders, no control characters, no
    leading dot (a hidden file), not too long. Its extension is kept."""
    base = re.split(r"[\\/]", name)[-1]
    base = "".join(c if c.isprintable() else " " for c in base)
    base = " ".join(base.split()).lstrip(".").strip() or "document"
    stem, dot, ext = base.rpartition(".")
    if not dot:
        return base[:120]
    stem = stem[: 120 - len(ext)].strip() or "document"
    return f"{stem}.{ext[:10].strip()}"


def _free(workspace: Workspace, relative: str, reserved: set[str]) -> Path:
    """``relative`` inside the Enzo folder, or ``name (2).pdf`` and so on if it is taken: a
    file is there, or its path (casefolded) is in ``reserved``."""
    first = workspace.resolve(relative)
    folder = relative.rpartition("/")[0]

    def free(path: Path) -> bool:
        return not path.exists() and f"{folder}/{path.name}".casefold() not in reserved

    if free(first):
        return first
    for n in range(2, 1000):
        candidate = first.with_name(f"{first.stem} ({n}){first.suffix}")
        if free(candidate):
            return candidate
    raise HTTPException(409, f"Too many files called {first.name} already.")


def _publish(workspace: Workspace, relative: str, reserved: set[str], part: Path) -> Path:
    """Gives the received ``part`` its name, never over another file: an upload of the same
    name that finished first keeps it, and this one becomes ``name (2)``."""
    for _ in range(1000):
        target = _free(workspace, relative, reserved)
        try:
            os.link(part, target)
        except FileExistsError:
            continue
        return target
    raise HTTPException(409, f"Too many files called {Path(relative).name} already.")


async def _receive(request: Request, folder: Path, most: int) -> Path:
    """The upload, written to a file of its own in ``folder`` as it arrives (never held whole
    in memory) and refused as soon as it passes ``most``: nothing is left behind by a refused or
    broken upload. Hidden while it arrives, so it is never offered half written."""
    too_big = HTTPException(413, f"That file is too big: the most is {most // 1_000_000} MB.")
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > most:
        raise too_big
    fd, name = tempfile.mkstemp(prefix=".", suffix=".part", dir=folder)
    part = Path(name)
    size = 0
    try:
        with os.fdopen(fd, "wb") as out:
            async for chunk in request.stream():
                size += len(chunk)
                if size > most:
                    raise too_big
                out.write(chunk)
            os.fchmod(out.fileno(), 0o644)  # mkstemp makes it 0600; a dropped file is 0644
        if size == 0:
            raise HTTPException(422, "That file is empty.")
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(part)
        raise
    return part
