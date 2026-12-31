"""Curated long-term memory (spec §6.2): durable facts, each with who said it, when, and where.

- **Write:** one fact per memory, in plain words. A correction is a new memory that names the one
  it replaces; the old one is kept as replaced and never recalled again (§6.2: never keep a
  superseded fact alongside the new one as if both were true).
- **Forget:** deletes the memory and the versions it replaced. Forgetting means gone.
- **Recall:** by meaning and by words (``enzo.semantic``, ADR 0030) once the embedding model is
  ready; until then (or with it off) Postgres full-text search (English stemming) over the text
  and who it is about, where any word of the query may match and better matches come first.
- **Never secrets** (§6.2): ``guard.secret_reason`` refuses them before anything is written.
- **One truth with Memory.md** (§11.2): the user may edit the file by hand. Before Enzo reads
  its memory or writes the file again, it reads their edits back (cheap: the file's size, time
  and inode first). A changed line corrects its memory, an added line is a new one, a removed
  line is forgotten: each as the user's own words, "edited by hand in Memory.md".
"""

import asyncio
import contextlib
import logging
import os
import re
import tempfile
import uuid
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from enzo.brain.models import Message, TextPart, ToolResult
from enzo.context import current_conversation, turn_var
from enzo.memory.always import OFF, Always, always_of, kept, why_sent
from enzo.memory.facts import (
    HAND_EDIT,
    KINDS,
    MEMORY_HEADING,
    Fact,
    Kind,
    SaidBy,
    memory_line_start,
    provenance,
    same_key,
)
from enzo.memory.guard import secret_reason
from enzo.memory.memory_md import MEMORY_FILE, Line, Parsed, before_ends, parse, render
from enzo.memory.must_know import SUBJECTS, must_know, other_script
from enzo.memory.sensitive import KeepOut, Topic
from enzo.store.recalled import FORGOTTEN, Gone, take_out
from enzo.store.schema import Conversation, MemoryRow, MessageRow

if TYPE_CHECKING:
    from enzo.semantic import SemanticIndex

log = logging.getLogger("enzo.memory")

__all__ = [
    "KINDS",
    "MEMORY_FILE",
    "RECALL",
    "Fact",
    "FileEdits",
    "Kind",
    "Memory",
    "MemoryRefusedError",
    "SaidBy",
    "provenance",
]

#: How many memories ride with each message at most (spec §3 step 2: only the top relevant).
RECALL = 6

MISSING = (
    "Memory.md was missing, so Enzo wrote it again and forgot nothing. To make Enzo forget "
    "something, delete its line, not the file."
)
UNREADABLE = (
    "Memory.md was not saved as plain text (UTF-8), so Enzo could not read the changes: it kept "
    "that copy as “{kept}” and wrote Memory.md again from its memory."
)
KEPT = (
    "Some lines in Memory.md were not memories Enzo can read (a memory is a line starting with "
    "“- ” under a heading), so they were kept under “Not saved” in the file."
)


class MemoryRefusedError(Exception):
    """A plain-language reason a memory was not saved or changed, for the brain to relay."""


@dataclass(slots=True)
class FileEdits:
    """What reading back the user's hand edits of Memory.md did."""

    changed: int = 0
    added: int = 0
    removed: int = 0
    #: In plain words, for the user: what was not saved and why (never a refused line's words).
    notes: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class _Seen:
    """The file as Enzo last wrote or read it: if all of this is the same, nobody changed it."""

    mtime_ns: int
    size: int
    inode: int


#: The ``about`` of the one memory that says what the user is called (the first run sets it).
NAME = "name"
#: The longest name the user can be called (the setup screen's and Memory's limit).
MAX_USER_NAME = 40
#: The one form a name memory takes when the user gave it (``call_me``).
_GOES_BY = re.compile(r"Goes by (.+)\.")


class Memory:
    def __init__(
        self,
        engine: AsyncEngine,
        workspace: Path | None = None,
        *,
        index: "SemanticIndex | None" = None,
        keep_out: KeepOut | None = None,
    ) -> None:
        self._sessions = async_sessionmaker(engine, expire_on_commit=False)
        self._workspace = workspace
        #: The user's switch for sensitive topics (ADR 0089); without it, nothing is held back.
        self._keep_out = keep_out
        #: Search by meaning (spec §6.3); without it, or until its model is ready, by words.
        self._index = index
        #: Reading edits back and writing the file never interleave (one gateway per database).
        self._lock = asyncio.Lock()
        self._seen: _Seen | None = None
        #: What hand edits read at the start did: for the next message (``renew_file``).
        self._waiting: FileEdits | None = None
        #: The user's lines Enzo could not read, and its notes: they stay in the file.
        self._kept: list[str] = []
        self._notes: list[str] = []
        #: Reading the file failed: never write over edits that were not read.
        self._unread = False
        #: Inside ``one_write``: Memory.md is written once at its end, not after every change.
        self._holding = 0
        self._held = False

    @property
    def file(self) -> Path | None:
        return self._workspace / MEMORY_FILE if self._workspace else None

    async def remember(  # noqa: PLR0913 - one fact's fields, all keyword-only
        self,
        text: str,
        *,
        kind: Kind,
        about: str | None = None,
        said_by: SaidBy = "user",
        happened_on: date | None = None,
        replaces: int | None = None,
        imported_from: str | None = None,
        topic: Topic | None = None,
        quiet: bool = False,
        always: Always | None = None,
    ) -> Fact:
        """Keep a fact. ``topic`` is what the brain says it is about, when sensitive: only a
        memory the brain chose to save has one (what the user typed is never checked). A correction
        keeps the quiet of the memory it replaces (ADR 0094); otherwise ``quiet`` says it.
        ``always`` is why the brain says it must come with every message; its words can say so
        too, and a correction keeps it (ADR 0121)."""
        text = " ".join(text.split())
        about = " ".join(about.split()) if about else None
        reason = secret_reason(f"{about or ''} {text}")
        if reason:
            msg = f"Not saved: {reason}, and Enzo never keeps those in its memory."
            raise MemoryRefusedError(msg)
        if self._keep_out is not None and (why := self._keep_out.refusal(topic)):
            raise MemoryRefusedError(why)
        async with self._lock:
            await self._read_back()  # a hand edit made meanwhile counts first, then this
            if replaces is None:
                key = (same_key(text), same_key(about or ""))
                for known in await self._facts():
                    if (same_key(known.text), same_key(known.about or "")) == key:
                        # Said again: one memory, not two; now with why it always comes, if new.
                        return await self._mark(known, always)
            before: str | None = None
            async with self._sessions.begin() as session:
                if replaces is not None:
                    old = await session.get(MemoryRow, replaces, with_for_update=True)
                    if old is None or old.status != "active":
                        msg = f"There is no current memory {replaces} to replace: search first."
                        raise MemoryRefusedError(msg)
                    old.status = "replaced"
                    quiet = quiet or old.quiet
                    before = old.always
                row = MemoryRow(
                    text=text,
                    kind=kind,
                    about=about,
                    said_by=said_by,
                    happened_on=happened_on,
                    replaces=replaces,
                    conversation_id=current_conversation(),
                    turn_id=turn_var.get(),
                    imported_from=imported_from,
                    quiet=quiet,
                    always=kept(always, text, kind, before, guess=said_by == "inferred"),
                )
                session.add(row)
                await session.flush()
                saved = row.id
            log.info(
                "memory.saved",
                extra={"memory": saved, "kind": kind, "said_by": said_by, "replaces": replaces},
            )
            self._changed()
            await self._write_file()
        (fact,) = await self._facts(MemoryRow.id == saved)
        return fact

    async def name(self) -> Fact | None:
        """The memory that says what the user is called, if one stands."""
        found = await self._facts(MemoryRow.kind == "about", MemoryRow.about == NAME)
        return found[0] if found else None

    async def call_me(self, name: str) -> Fact:
        """Keep what the user is called, in place of the name kept before (one stands at a
        time). ``name`` is checked by the caller: plain words, never an instruction."""
        old = await self.name()
        return await self.remember(
            f"Goes by {name}.", kind="about", about=NAME, replaces=old.id if old else None
        )

    async def name_note(self, _conversation: object = None) -> str | None:
        """With every message: what the user is called, so Enzo uses it without a search for it
        (recall only finds what a message is about). Not when they made it quiet (ADR 0094)."""
        fact = await self.name()
        if fact is None or fact.quiet or fact.said_by != "user":
            return None
        # Sent unasked with every message, so only the exact form ``call_me`` keeps, with a name
        # that passes the setup screen's check: a guess Enzo kept, or a line edited into
        # something longer, never rides along.
        from enzo.persona import clean_name  # noqa: PLC0415 - persona imports memory's callers

        said = _GOES_BY.fullmatch(fact.text)
        if said is None or clean_name(said[1], MAX_USER_NAME) != said[1]:
            return None
        return f"What the user is called, from their memory (number {fact.id}): {fact.text}"

    def sensitive_notice(self, topic: Topic | None) -> str | None:
        """After a memory about ``topic`` was kept: what to tell the user, the first time only."""
        return None if self._keep_out is None else self._keep_out.first_notice(topic)

    async def forget(self, memory_id: int) -> Fact:
        """Delete a current memory and every version before it."""
        async with self._lock:
            await self._read_back()
            found = await self._facts(MemoryRow.id == memory_id)
            if not found:
                msg = f"There is no current memory {memory_id}."
                raise MemoryRefusedError(msg)
            async with self._sessions.begin() as session:
                versions = await _forget(session, memory_id)
            log.info("memory.forgotten", extra={"memory": memory_id, "versions": versions})
            self._changed()
            await self._write_file()
        return found[0]

    async def tidy(self, conversation_id: uuid.UUID, newest: int) -> int:
        """After a turn's save: a memory forgotten while the turn ran leaves what it just saved
        (its recall line, a tool's result naming it). The lock is held for this check only,
        never while the model works, so a forget waits at most for one save's check."""
        if newest <= 0:
            return 0
        async with self._lock, self._sessions.begin() as session:
            gone = await gone_since(session, conversation_id, newest)
            if not gone:
                return 0
            changed = await take_out(session, gone_memories(gone, chats=[conversation_id]))
        log.info("memory.tidied", extra={"memories": gone, "messages": changed})
        return changed

    async def set_quiet(self, memory_id: int, quiet: bool) -> Fact:
        """Turn quiet on or off for a current memory, in place (ADR 0094): not a new version."""
        async with self._lock:
            await self._read_back()
            async with self._sessions.begin() as session:
                row = await session.get(MemoryRow, memory_id, with_for_update=True)
                if row is None or row.status != "active":
                    msg = f"There is no current memory {memory_id}."
                    raise MemoryRefusedError(msg)
                row.quiet = quiet
            log.info("memory.quiet", extra={"memory": memory_id, "quiet": quiet})
            await self._write_file()
        (fact,) = await self._facts(MemoryRow.id == memory_id)
        return fact

    async def _mark(self, fact: Fact, always: Always | None) -> Fact:
        """The brain's own mark on a memory that has none: never over the user's "off"."""
        mark = kept(always, fact.text, fact.kind, None, guess=fact.said_by == "inferred")
        if always is None or mark is None:
            return fact
        async with self._sessions.begin() as session:
            row = await session.get(MemoryRow, fact.id, with_for_update=True)
            if row is not None and row.always is None:
                row.always = mark
        (found,) = await self._facts(MemoryRow.id == fact.id)
        return found

    async def set_always(self, memory_id: int, always: bool) -> Fact:
        """The user's own choice (ADR 0121): this memory comes with every message, or only when a
        message is about it. Taken off, neither the brain nor its words put it back."""
        async with self._lock:
            await self._read_back()
            async with self._sessions.begin() as session:
                row = await session.get(MemoryRow, memory_id, with_for_update=True)
                if row is None or row.status != "active":
                    msg = f"There is no current memory {memory_id}."
                    raise MemoryRefusedError(msg)
                row.always = (always_of(row.text, row.kind) or "self") if always else OFF
            log.info("memory.always", extra={"memory": memory_id, "always": always})
        (fact,) = await self._facts(MemoryRow.id == memory_id)
        return fact

    async def always(self) -> list[Fact]:
        """What comes with every message, whatever it is about (ADR 0121), oldest first. A quiet
        one only when leaving it out could hurt the user. The user's name has its own note."""
        await self._read_for_later()
        found = await self._facts(MemoryRow.always.is_not(None), MemoryRow.always != OFF)
        return [f for f in reversed(found) if f.always and (f.kind, f.about) != ("about", NAME)]

    async def all(self) -> list[Fact]:
        """Every current memory, newest first."""
        await self.read_edits()
        return await self._facts()

    async def current(self, ids: Sequence[int]) -> dict[int, Fact]:
        """Those of these memories that still stand: forgotten or replaced ones are left out."""
        return {f.id: f for f in await self._facts(MemoryRow.id.in_(list(ids)))}

    async def search(
        self, query: str, limit: int = RECALL, *, mode: Literal["recall", "search"] = "search"
    ) -> list[Fact]:
        """Current memories ``query`` is about, best match first: by meaning and words once the
        model is ready (``recall``: only close matches), else matching any word of it."""
        await self.read_edits()
        if self._index is not None and self._index.by_meaning:
            hits = await self._index.find(query, sources={"memory"}, limit=limit, mode=mode)
            ranked = [h.memory_id for h in hits if h.memory_id is not None]
            found = {f.id: f for f in await self._facts(MemoryRow.id.in_(ranked))}
            return [found[i] for i in ranked if i in found]
        async with self._sessions() as session:
            ids = (
                await session.execute(
                    text(
                        """
                        WITH q AS (
                            -- The lexemes are stemmed already: 'simple' keeps them as they are
                            -- ('english' would stem them again: "coffe" became "coff", #90).
                            SELECT to_tsquery('simple', string_agg(quote_literal(l), ' | '))
                                AS query
                            FROM unnest(tsvector_to_array(to_tsvector('english', :query))) AS l
                        )
                        SELECT m.id FROM memories AS m, q
                        WHERE m.status = 'active' AND q.query IS NOT NULL
                          AND m.search @@ q.query
                        ORDER BY ts_rank_cd(m.search, q.query) DESC, m.created_at DESC, m.id DESC
                        LIMIT :limit
                        """
                    ),
                    {"query": query, "limit": limit},
                )
            ).scalars()
            order = list(ids)
        if not order:
            return []
        found = {f.id: f for f in await self._facts(MemoryRow.id.in_(order))}
        return [found[i] for i in order if i in found]

    async def recall(self, message: str) -> list[Fact]:
        """What rides with a new message: the few memories it is about (spec §3 step 2), never a
        quiet one (ADR 0094); the gap it leaves is not filled from further down. First come those
        that are dangerous to miss, such as an allergy, when they bear on it (ADR 0020 #12)."""
        found = await self.search(message, RECALL, mode="recall")
        facts = await self._must_know(message)
        first = {f.id for f in facts}
        facts += [f for f in found if not f.quiet and f.id not in first]
        if facts:
            log.info("memory.recalled", extra={"memories": [f.id for f in facts]})
        return facts

    async def _must_know(self, message: str) -> list[Fact]:
        if not message.strip():
            return []
        facts = must_know(await self._facts())
        # Whether the message bears on them takes the model, which reads English. When Enzo
        # cannot tell they come: a line too many is better than a missed allergy.
        if facts and self._index is not None and not other_script(message):
            touches = await self._index.touches(message, SUBJECTS)
            return [] if touches is False else facts
        return facts

    async def outranked(self, facts: Sequence[Fact]) -> dict[int, int]:
        """For each of ``facts`` that another of them about the same thing outranks: the number
        of the one that holds (spec §6.2 "reconcile conflicts, and use the latest decision", §14
        stale memory). What the user said outranks what Enzo inferred, whenever each was learned
        (a guess is no correction); otherwise the later one holds. Empty without the model:
        words alone cannot tell."""
        if self._index is None or len(facts) < 2:
            return {}
        rank = {f.id: (f.said_by != "inferred", f.learned_at, f.id) for f in facts}
        holds: dict[int, int] = {}
        for pair in await self._index.alike(rank):
            loser, winner = sorted(pair, key=rank.__getitem__)
            if loser not in holds or rank[winner] > rank[holds[loser]]:
                holds[loser] = winner
        return holds

    async def read_edits(self) -> FileEdits | None:
        """Read back what the user changed in Memory.md by hand since Enzo last looked.

        None when there is nothing to tell: no change, or only a change of layout. Cheap when the
        file is as Enzo left it: its size, time and inode are compared; it is not even opened.
        """
        if self.file is None:
            return None
        async with self._lock:
            found = await self._read_back()
            waiting, self._waiting = self._waiting, None
            if found is None:
                return waiting
            if waiting is not None:
                found.notes = waiting.notes + found.notes
            return found

    async def _read_for_later(self) -> None:
        """Read hand edits where no one hears what they did: it waits for the next message."""
        if self.file is None:
            return
        async with self._lock:
            found = await self._read_back()
            if found is not None and self._waiting is not None:
                found.notes = self._waiting.notes + found.notes
            self._waiting = found or self._waiting

    async def renew_file(self) -> None:
        """At the gateway's start: a copy from before Enzo wrote a last line is written once more
        with one, so a cut is noticed from now on. Hand edits in it are read first, and what they
        did waits for the next message."""
        path = self.file
        if path is None:
            return
        async with self._lock:
            if await asyncio.to_thread(_before_ends, path):
                self._waiting = await self._read_back()

    async def _read_back(self) -> FileEdits | None:
        path = self.file
        if path is None:
            return None
        try:
            return await self._reconcile(path)
        except Exception:  # a broken read never costs the user their edit, nor the turn
            log.exception("memory.file_unread")
            self._unread = True
            return None

    async def _reconcile(self, path: Path) -> FileEdits | None:
        stat = await asyncio.to_thread(_stat, path)
        if stat is not None and stat == self._seen:
            return None
        if stat is None:  # never written, or deleted by hand: write it again, forget nothing
            self._unread = False
            if not await self._facts():
                self._seen = None
                return None
            await self._write_file()
            return FileEdits(notes=[MISSING])
        try:
            body = await asyncio.to_thread(path.read_text, encoding="utf-8")
        except UnicodeDecodeError:
            kept = await asyncio.to_thread(_set_aside, path)
            self._unread = False
            await self._write_file()
            return FileEdits(notes=[UNREADABLE.format(kept=kept)])
        parsed = parse(body)
        saved_at = datetime.fromtimestamp(stat.mtime_ns / 1e9, UTC)
        async with self._sessions.begin() as session:
            edits, file_notes = await _apply(session, parsed, saved_at)
        self._unread = False
        self._kept, kept_notes = _keepable(parsed.kept)
        self._notes = [n for n in parsed.notes if not secret_reason(n)] + file_notes + kept_notes
        edits.notes = file_notes + kept_notes
        if self._kept and parsed.moved:
            edits.notes.append(KEPT)
        if edits.changed or edits.added or edits.removed:
            log.info(
                "memory.file_edits",
                extra={"changed": edits.changed, "added": edits.added, "removed": edits.removed},
            )
            self._changed()
        if edits.changed or edits.added or edits.removed or edits.notes:
            await self._write_file()
            return edits
        if before_ends(body):
            await self._write_file()
        else:
            self._seen = stat  # only the layout changed: the user's file stays as they left it
        return None

    def _changed(self) -> None:
        """Memories changed: the search index picks them up (it also checks before searching)."""
        if self._index is not None:
            self._index.wake()

    async def _facts(self, *where: object) -> list[Fact]:
        async with self._sessions() as session:
            rows = await session.execute(
                select(MemoryRow, Conversation.title)
                .outerjoin(Conversation, Conversation.id == MemoryRow.conversation_id)
                .where(MemoryRow.status == "active", *where)  # type: ignore[arg-type]
                .order_by(MemoryRow.created_at.desc(), MemoryRow.id.desc())
            )
            return [_fact(row, title) for row, title in rows]

    @contextlib.asynccontextmanager
    async def one_write(self) -> AsyncIterator[None]:
        """Many changes in a row (an import of hundreds of lines) write Memory.md once, at the
        end: rewriting the whole file after each change made an import slower with every line
        (found 2026-12-23: 8 s per 100 lines at the start, 62 s per 100 after 800). Hand edits
        made meanwhile are still read back first."""
        self._holding += 1
        try:
            yield
        finally:
            if self._holding == 1 and self._held:
                async with self._lock:
                    try:
                        await self._read_back()  # still held: a rewrite it needs waits too
                    finally:
                        self._holding -= 1
                        self._held = False
                    await self._write_file()
            else:
                self._holding -= 1

    async def _write_file(self) -> None:
        path = self.file
        if path is None or self._unread:
            return
        if self._holding:
            self._held = True
            return
        body = render(
            await self._facts(), written_at=datetime.now(UTC), kept=self._kept, notes=self._notes
        )
        self._seen = await asyncio.to_thread(_write_whole, path, body)


async def _apply(
    session: AsyncSession, parsed: Parsed, saved_at: datetime
) -> tuple[FileEdits, list[str]]:
    """Apply a hand edit to the table, in one transaction: all of it or nothing."""
    rows = {r.id: r for r in await session.scalars(select(MemoryRow).with_for_update())}
    merge = _Merge(rows, saved_at)
    merge.match(parsed)
    edits = FileEdits()
    for old, line in merge.changes:
        reason = secret_reason(f"{line.about or ''} {line.text}")
        if reason:
            what = "changed" if old is not None else "added"
            merge.note(
                f"a line you {what} under {KINDS[line.kind]} was not saved: {reason}, and Enzo "
                "never keeps those." + (" Its memory stays as it was." if old is not None else "")
            )
            continue
        if old is not None:
            old.status = "replaced"
            edits.changed += 1
        else:
            edits.added += 1
        session.add(
            MemoryRow(
                text=line.text,
                kind=line.kind,
                about=line.about,
                said_by="user",
                replaces=old.id if old is not None else None,
                turn_id=HAND_EDIT,
                quiet=line.quiet,
                always=kept(None, line.text, line.kind, old.always if old is not None else None),
            )
        )
    for row in merge.removed(parsed.written_at):
        await _forget(session, row.id)
        edits.removed += 1
    edits.changed += merge.toggled
    await session.flush()
    return edits, merge.notes


class _Merge:
    """Which lines of the user's copy stand for which memories, and what they change.

    Which wins when the file and the table both changed since Enzo wrote the copy the user edited
    (ADR 0023): a line the user did not change never undoes a change made in chat; a line they
    did change wins when it was saved after the chat's change of that memory; a memory forgotten
    in chat stays forgotten; a memory learned after that copy was written is never "removed".
    """

    def __init__(self, rows: dict[int, MemoryRow], saved_at: datetime) -> None:
        self.rows = rows
        self.after = {r.replaces: r for r in rows.values() if r.replaces is not None}
        self.active = [r for r in rows.values() if r.status == "active"]
        self.saved_at = saved_at
        #: Current memories some line in the file stands for.
        self.stands: set[int] = set()
        #: (the memory a line changes, or None for a new one; the line).
        self.changes: list[tuple[MemoryRow | None, Line]] = []
        self.notes: list[str] = []
        #: Memories whose ``quiet`` word the user added or removed (ADR 0094).
        self.toggled = 0
        self._day = f"> {datetime.now(UTC):%-d %b %Y}:"

    def note(self, words: str) -> None:
        self.notes.append(f"{self._day} {words}")

    def current(self, memory_id: int | None) -> MemoryRow | None:
        """The current version of a memory: its later corrections followed to the newest."""
        row = self.rows.get(memory_id) if memory_id is not None else None
        while row is not None and row.status != "active":
            row = self.after.get(row.id)
        return row

    def match(self, parsed: Parsed) -> None:
        unnumbered = [line for line in parsed.lines if line.id is None]
        for line in parsed.lines:
            if line.id is not None and not self._numbered(line):
                unnumbered.append(line)  # the same memory twice: the second copy is new words
        for line in unnumbered:
            known = next((r for r in self.active if line.same_as(r.kind, r.about, r.text)), None)
            if known is None:
                self.changes.append((None, line))
            else:
                self.stands.add(known.id)  # it lost its number, or is there twice
        for number in parsed.emptied:
            head = self.current(number)
            if head is not None:
                self.stands.add(head.id)
                self.note(
                    f"the line for #{number} had no words left, so Enzo kept that memory as it "
                    "was. To make Enzo forget it, delete the whole line."
                )

    def _numbered(self, line: Line) -> bool:
        """Match a line by its number; False when that memory already has a line."""
        row = self.rows.get(line.id) if line.id is not None else None
        head = self.current(line.id)
        if row is None or head is None:
            self.note(
                f"a line numbered #{line.id} is for a memory you asked Enzo to forget, so it was "
                "left out. To keep it, add it again as a new line, without the number."
            )
            return True
        if head.id in self.stands:
            return False
        self.stands.add(head.id)
        if line.same_as(row.kind, row.about, row.text):
            if head is row and line.quiet != row.quiet:
                row.quiet = line.quiet  # the word added or removed: in place, no new version
                self.toggled += 1
            return True  # unchanged, or an older copy of it: the newer version stands
        if head is not row and self.saved_at <= head.created_at:
            self.note(
                f"your change to #{line.id} was not saved: Enzo learned a newer version in chat "
                f"(#{head.id}), and the newer one counts."
            )
            return True
        self.changes.append((head, line))
        return True

    def removed(self, written_at: datetime | None) -> list[MemoryRow]:
        """Memories whose line the user deleted: only those their copy had."""
        missing = [r for r in self.active if r.id not in self.stands]
        if missing and written_at is None:
            self.note(
                "Memory.md was cut short, or had lost one of the two lines (near its top, and its "
                "last) that tell Enzo which copy it is, so nothing was removed from memory. To "
                "make Enzo forget something, delete just its line."
            )
            return []
        return [r for r in missing if written_at is not None and r.created_at <= written_at]


async def _forget(session: AsyncSession, memory_id: int) -> int:
    """Delete a memory and every version before it; how many rows went. Their words go from
    every chat they reached, in the same transaction (``enzo.store.recalled``): the one path for
    /forget, the web's Delete, the brain's ``forget`` and a line removed by hand."""
    chain = [memory_id]
    texts: list[str] = []
    row = await session.get(MemoryRow, memory_id)
    while row is not None:
        texts += [t for t in (row.text, row.about) if t]
        if row.replaces is None:
            break
        chain.append(row.replaces)
        row = await session.get(MemoryRow, row.replaces)
    await session.execute(delete(MemoryRow).where(MemoryRow.id.in_(chain)))
    await take_out(session, gone_memories(chain, texts))
    return len(chain)


def gone_memories(
    ids: Sequence[int], texts: Sequence[str] = (), chats: Sequence[uuid.UUID] | None = None
) -> Gone:
    """Where deleted memories' words can be in a saved chat: their recall lines, the memory
    tools' results and ``remember``'s own arguments (ADR 0007)."""
    starts = tuple(memory_line_start(i) for i in ids)
    known = {same_key(t) for t in texts}

    def lost(args: dict[str, Any]) -> list[str]:
        if same_key(str(args.get("text", ""))) not in known:
            return []
        return [str(args[k]) for k in ("text", "about") if args.get(k)]

    return Gone(
        heading=MEMORY_HEADING,
        marks=[s.removeprefix("- ") for s in starts],
        record=lambda line: line.startswith(starts),
        tools=MEMORY_TOOLS,
        in_result=lambda shown: _forgotten(shown, set(ids)),
        arguments_of=("remember",),
        card=lambda args: args.get("id") in set(ids),
        texts=texts,
        chats=chats,
        lost=lost if texts else None,
    )


async def gone_since(session: AsyncSession, conversation_id: uuid.UUID, newest: int) -> list[int]:
    """Memories the chat's ``newest`` saved messages name that no longer exist: forgotten while
    the turn that saved them ran (security review, 2026-12-23)."""
    rows = await session.scalars(
        select(MessageRow.body)
        .where(MessageRow.conversation_id == conversation_id, MessageRow.role.in_(("user", "tool")))
        .order_by(MessageRow.seq.desc())
        .limit(newest)
    )
    named: set[int] = set()
    for body in rows:
        named |= _named(Message.model_validate(body))
    if not named:
        return []
    known = set(await session.scalars(select(MemoryRow.id).where(MemoryRow.id.in_(named))))
    return sorted(named - known)


def _forgotten(shown: dict[str, object], ids: set[int]) -> dict[str, object] | None:
    """A memory as a memory tool showed it (``{"id": 3, "text": …}``), its words forgotten."""
    if shown.get("id") not in ids or "text" not in shown:
        return None
    return {
        k: FORGOTTEN if k in ("text", "about") and isinstance(v, str) else v
        for k, v in shown.items()
    }


def _named(message: Message) -> set[int]:
    out: set[int] = set()
    for part in message.parts[1:] if message.role == "user" else message.parts:
        if isinstance(part, TextPart) and part.text.startswith(MEMORY_HEADING):
            out |= {int(m) for m in _LINE.findall(part.text)}
        elif isinstance(part, ToolResult) and part.name in MEMORY_TOOLS:
            out |= {int(m) for m in _RESULT_ID.findall(part.content)}
    return out


#: A recalled memory's line, and a memory's number in a memory tool's result.
_LINE = re.compile(r"^- #(\d+) ", re.MULTILINE)
_RESULT_ID = re.compile(r'"id":\s*(\d+)')
#: The tools whose results name memories by number.
MEMORY_TOOLS = ("remember", "forget", "search_memory")


def _keepable(lines: Sequence[str]) -> tuple[list[str], list[str]]:
    """The user's unread lines to keep in the file, and a note for each one that cannot be."""
    kept, notes = [], []
    day = f"> {datetime.now(UTC):%-d %b %Y}:"
    for line in lines:
        reason = secret_reason(line)
        if reason:
            notes.append(
                f"{day} a line Enzo could not read as a memory was taken out of the file: "
                f"{reason}, and Enzo never keeps those."
            )
        else:
            kept.append(line)
    return kept, notes


def _before_ends(path: Path) -> bool:
    try:
        return before_ends(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):  # missing or unreadable: the next read says so
        return False


def _stat(path: Path) -> _Seen | None:
    try:
        found = path.stat()
    except FileNotFoundError:
        return None
    return _Seen(found.st_mtime_ns, found.st_size, found.st_ino)


def _set_aside(path: Path) -> str:
    """Keep a copy Enzo cannot read next to it, so writing the file again loses nothing."""
    stamp = datetime.now(UTC).strftime("%Y-%m-%d %H%M%S")
    target = path.with_name(f"Memory (unreadable copy {stamp}).md")
    path.replace(target)
    return target.name


def _write_whole(path: Path, body: str) -> _Seen:
    """Write the file next to its place, then swap it in: a reader never sees half of it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".memory-", suffix=".tmp")
    try:
        # mkstemp makes the file readable by the user only: personal details stay theirs.
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            out.write(body)
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise
    seen = _stat(path)
    if seen is None:
        msg = f"{path} went missing as it was written"
        raise FileNotFoundError(msg)
    return seen


def _fact(row: MemoryRow, chat: str | None) -> Fact:
    return Fact(
        id=row.id,
        text=row.text,
        kind=row.kind,  # type: ignore[arg-type]  # the table's check keeps it one of Kind
        about=row.about,
        said_by=row.said_by,  # type: ignore[arg-type]
        happened_on=row.happened_on,
        learned_at=row.created_at,
        chat=chat,
        conversation_id=row.conversation_id,
        edited_by_hand=row.turn_id == HAND_EDIT,
        imported_from=row.imported_from,
        quiet=row.quiet,
        always=why_sent(row.always, row.text, row.quiet),
    )
