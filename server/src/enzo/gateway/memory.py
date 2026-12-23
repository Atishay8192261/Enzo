"""``/memory``: what Enzo remembers, with where each fact came from, and forgetting one (§15.2)."""

import contextlib
import logging
import uuid
from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, params, status
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from enzo.agent.service import ConversationService
from enzo.gateway.conversations import ServiceDep
from enzo.memory import Fact, Memory, MemoryRefusedError, provenance
from enzo.memory.importing import (
    HIDDEN,
    MAX_BYTES,
    PROMPT,
    Candidate,
    ImportTooLargeError,
    candidates,
)
from enzo.memory.sensitive import KeepOut
from enzo.memory.store import MAX_USER_NAME
from enzo.paths import shown
from enzo.people.records import PeopleRefusedError
from enzo.people.store import NewFact
from enzo.persona import clean_name
from enzo.semantic import status_line

log = logging.getLogger("enzo.gateway.memory")


class MemoryOut(BaseModel):
    id: int
    text: str
    kind: str
    about: str | None
    said_by: str
    happened_on: date | None
    learned_at: datetime
    #: The chat it was learned in (its title), when that chat still exists.
    chat: str | None
    conversation_id: uuid.UUID | None
    #: All of it in words: "you said, 20 Nov 2026, in “Trip to NYC”".
    source: str
    #: The user asked Enzo not to bring it up unasked (ADR 0094).
    quiet: bool
    #: Why it comes with every message (ADR 0121); null: only when a message is about it.
    always: Literal["safety", "diet", "self", "manner"] | None


class NameIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: What the user wants to be called, as they typed it.
    name: str = Field(max_length=200)


class NameOut(BaseModel):
    #: The memory that holds it (in the list, and /forget removes it); null: none yet.
    memory: MemoryOut | None


#: A first name or a nickname, not a sentence.


class QuietIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quiet: StrictBool


class AlwaysIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    always: StrictBool


class MemoryListOut(BaseModel):
    memories: list[MemoryOut]
    #: Where the readable copy is, as the user types it: ~/Enzo/Memory.md.
    file: str | None
    #: Whether Enzo also finds things by meaning, in plain words (ADR 0030); None without it.
    search: str | None = None


class ImportIn(BaseModel):
    """A paste from another assistant (ADR 0064): only read, never followed."""

    #: Which assistant it came from, as the user named it: "ChatGPT".
    source: str = Field(min_length=1, max_length=40, pattern=r"^[\w .'-]+$")
    paste: str = Field(min_length=1, max_length=MAX_BYTES)


class ImportRow(BaseModel):
    n: int
    text: str
    kind: str
    mark: Literal["secret", "duplicate", "person", "instruction"] | None
    note: str | None
    checked: bool
    learned: str | None


class ImportCard(BaseModel):
    rows: list[ImportRow]


class SaveImportIn(ImportIn):
    #: The rows the user ticked, by number.
    picked: list[int] = Field(max_length=1000)


class ImportedOut(BaseModel):
    #: Saved as memories, and as facts about people.
    memories: int
    people: int
    #: Rows not saved, in words ("line 4: a secret").
    skipped: list[str]


class SensitiveOut(BaseModel):
    on: StrictBool
    #: What it means now, in plain words.
    words: str


class SensitiveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    on: StrictBool


def _keep_out(request: Request) -> KeepOut:
    keep_out: KeepOut | None = getattr(request.app.state, "keep_out", None)
    if keep_out is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Sensitive topics are not set up here")
    return keep_out


def memory_routes(auth: params.Depends) -> APIRouter:
    router = APIRouter(prefix="/memory", dependencies=[auth])

    @router.get("")
    async def list_memory(s: ServiceDep) -> MemoryListOut:
        memory = _memory(s.memory)
        return MemoryListOut(
            memories=[_out(f) for f in await memory.all()],
            file=shown(memory.file) if memory.file else None,
            search=status_line(await s.index.status()) if s.index else None,
        )

    @router.get("/import")
    async def import_prompt() -> dict[str, str]:
        """What to ask the other assistant."""
        return {"prompt": PROMPT}

    @router.post("/import")
    async def import_card(body: ImportIn, s: ServiceDep) -> ImportCard:
        """The card: each line of the paste with its mark. Nothing is saved."""
        rows = await _rows(body.paste, _memory(s.memory))
        return ImportCard(rows=[_row(r) for r in rows])

    @router.post("/import/save")
    async def import_save(body: SaveImportIn, s: ServiceDep) -> ImportedOut:
        """Save the ticked rows, read again from the same paste (so nothing the app sends can
        change a row): never a secret, never twice."""
        return await _save(body, s)

    @router.get("/sensitive")
    async def sensitive(request: Request) -> SensitiveOut:
        keep_out = _keep_out(request)
        return SensitiveOut(on=keep_out.on(), words=keep_out.words())

    @router.put("/sensitive")
    async def set_sensitive(body: SensitiveIn, request: Request) -> SensitiveOut:
        """Typed or tapped by the user in an app: the brain has no way to turn it off."""
        keep_out = _keep_out(request)
        keep_out.set(body.on)
        return SensitiveOut(on=keep_out.on(), words=keep_out.words())

    @router.get("/name")
    async def name(s: ServiceDep) -> NameOut:
        found = await _memory(s.memory).name()
        return NameOut(memory=_out(found) if found else None)

    @router.put("/name")
    async def call_me(body: NameIn, s: ServiceDep) -> NameOut:
        """Typed by the user (the first run): kept as a memory they can see and forget, in place
        of the name kept before."""
        name = clean_name(body.name, MAX_USER_NAME)
        if name is None:
            msg = (
                f"That name can't be used: up to {MAX_USER_NAME} letters or digits, with "
                "spaces, dots, hyphens or apostrophes between"
            )
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, msg)
        try:
            return NameOut(memory=_out(await _memory(s.memory).call_me(name)))
        except MemoryRefusedError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None

    @router.put("/{memory_id}/quiet")
    async def set_quiet(memory_id: int, body: QuietIn, s: ServiceDep) -> MemoryOut:
        """Typed or tapped by the user: the brain cannot make a memory quiet or loud."""
        try:
            return _out(await _memory(s.memory).set_quiet(memory_id, body.quiet))
        except MemoryRefusedError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from None

    @router.put("/{memory_id}/always")
    async def set_always(memory_id: int, body: AlwaysIn, s: ServiceDep) -> MemoryOut:
        """Typed or tapped by the user: only they take a fact off what always comes along."""
        try:
            return _out(await _memory(s.memory).set_always(memory_id, body.always))
        except MemoryRefusedError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from None

    @router.delete("/{memory_id}", status_code=status.HTTP_204_NO_CONTENT)
    async def forget(memory_id: int, s: ServiceDep) -> None:
        try:
            await _memory(s.memory).forget(memory_id)
        except MemoryRefusedError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from None

    return router


def _memory(memory: Memory | None) -> Memory:
    if memory is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "memory is not set up")
    return memory


def _out(f: Fact) -> MemoryOut:
    return MemoryOut(
        id=f.id,
        text=f.text,
        kind=f.kind,
        about=f.about,
        said_by=f.said_by,
        happened_on=f.happened_on,
        learned_at=f.learned_at,
        chat=f.chat,
        conversation_id=f.conversation_id,
        source=provenance(f),
        quiet=f.quiet,
        always=f.always,
    )


async def _rows(paste: str, memory: Memory) -> list[Candidate]:
    try:
        return candidates(paste, await memory.all())
    except ImportTooLargeError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None


def _row(r: Candidate) -> ImportRow:
    return ImportRow(
        n=r.n,
        text=HIDDEN if r.mark == "secret" else r.text,  # the user has it: never sent back
        kind=r.kind,
        mark=r.mark,
        note=r.note,
        checked=r.checked,
        learned=r.learned,
    )


async def _save(body: SaveImportIn, s: ConversationService) -> ImportedOut:
    memory = _memory(s.memory)
    rows = await _rows(body.paste, memory)  # duplicates of what is saved now are known again
    picked = set(body.picked)
    saved: set[int] = set()
    out = ImportedOut(memories=0, people=0, skipped=[])
    async with contextlib.AsyncExitStack() as writes:  # each file written once, not per line
        await writes.enter_async_context(memory.one_write())
        if s.people is not None:
            await writes.enter_async_context(s.people.one_write())
        for row in rows:
            if row.n not in picked:
                continue
            never = row.mark in ("secret", "instruction")  # a paste never gives Enzo orders
            if never or row.memory is not None or row.same_as in saved:
                out.skipped.append(f"line {row.n}: {row.note}")
                continue
            try:
                if row.person and s.people is not None:  # a repeated person line too
                    noted = await s.people.note(
                        name=row.person,
                        relation=row.relation,
                        facts=[NewFact("other", row.text)],
                        imported_from=body.source.strip(),
                    )
                    if not noted.added:
                        out.skipped.append(f"line {row.n}: People already has this")
                        continue
                    out.people += 1
                else:
                    await memory.remember(
                        row.text, kind=row.kind, imported_from=body.source.strip()
                    )
                    out.memories += 1
                saved.add(row.n)
            except (MemoryRefusedError, PeopleRefusedError) as exc:
                out.skipped.append(f"line {row.n}: {exc}")
    log.info(
        "memory.imported",
        extra={"memories": out.memories, "people": out.people, "skipped": len(out.skipped)},
    )
    return out
