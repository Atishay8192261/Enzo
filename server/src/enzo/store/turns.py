"""The saved line (ADR 0117): every message and job is a row before Enzo says it has it.

A row waits, runs and ends. It holds the message only until the chat does; the chat, not this
table, is the record of what was said. One gateway works on a database, so at its start every
row that still reads as running was cut off.
"""

import hashlib
import json
import uuid
from collections.abc import Collection, Iterable, Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime, timedelta
from itertools import takewhile
from typing import Any, Literal

from sqlalchemy import ColumnElement, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from enzo.store.schema import Conversation, TurnRow

type Ended = Literal["done", "failed", "stopped"]

#: A turn that goes on from where the chat stopped: it brings no message of its own.
RESUME = "resume"
#: The same, made by the user's answer to the last open card, in one save with it.
ANSWER = "answer"
#: Both go before anything else that waits: a chat never moves on over a turn that goes on.
GOES_ON = (RESUME, ANSWER)
#: The most that may wait in one chat. More is refused out loud, never dropped.
MAX_WAITING = 20
#: How long the row of an ended turn stays, so a message sent again late still finds it.
KEPT_FOR = timedelta(days=7)


class LineFullError(Exception):
    """Too much waits in this chat already."""


class BusyError(Exception):
    """A turn runs in this chat, so there is none to go on with."""


class NotTheSameMessageError(Exception):
    """A message came with the id of another one."""


@dataclass(frozen=True, slots=True)
class Asked:
    """A message and what came with it, as it waits. Never logged: the words stay out of repr."""

    text: str = field(repr=False)
    images: tuple[str, ...] = ()
    timezone: str | None = None
    device: str | None = None
    note: str | None = field(default=None, repr=False)
    received_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def body(self) -> dict[str, Any]:
        return asdict(self) | {"received_at": self.received_at.isoformat()}

    @classmethod
    def of(cls, body: dict[str, Any]) -> "Asked":
        images, at = tuple(body["images"]), datetime.fromisoformat(body["received_at"])
        return cls(**{**body, "images": images, "received_at": at})

    def digest(self) -> str:
        """The same words and pictures: when it was sent, and from where, may differ."""
        said = json.dumps([self.text, *self.images])
        return hashlib.sha256(said.encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class Job:
    """A row of the line."""

    id: uuid.UUID
    conversation_id: uuid.UUID
    origin: str
    state: str
    #: None: the chat holds the message already (or it is a ``RESUME``).
    asked: Asked | None
    crashes: int
    created_at: datetime
    #: It ran before, and was cut off.
    cut: bool
    #: The turn that answers this message, when it went together with others.
    joined_to: uuid.UUID | None = None
    later: bool = False

    @classmethod
    def of(cls, row: TurnRow) -> "Job":
        return cls(
            id=row.id,
            conversation_id=row.conversation_id,
            origin=row.origin,
            state=row.state,
            asked=Asked.of(row.body) if row.body is not None else None,
            crashes=row.crashes,
            created_at=row.created_at,
            cut=row.state == "waiting" and row.started_at is not None,
            joined_to=row.joined_to,
            later=row.later,
        )


@dataclass(frozen=True, slots=True)
class Next:
    """What runs now in a chat, and how much still waits behind it."""

    job: Job | None
    #: Messages that went into ``job``'s, by id.
    joined: tuple[uuid.UUID, ...] = ()
    waiting: int = 0
    #: ``job`` never ran before.
    fresh: bool = True


def _with_joined(job: uuid.UUID) -> ColumnElement[bool]:
    return or_(TurnRow.id == job, TurnRow.joined_to == job)


async def keep_turn(session: AsyncSession, job: uuid.UUID, ends: Ended | None) -> None:
    """Part of the save that put ``job``'s message in the chat: the row lets go of the words,
    and ends if the turn did (``ends``), both or neither with that save."""
    if ends is None:
        await session.execute(update(TurnRow).where(_with_joined(job)).values(body=None))
    else:
        await _end(session, job, ends)


class TakenBackError(Exception):
    """A message that was about to join a turn does not wait any more."""


async def join_turn(session: AsyncSession, job: uuid.UUID, taken: Collection[uuid.UUID]) -> None:
    """Part of the save that puts messages sent while ``job`` ran in its chat: from here they
    are the turn's, so a crash can neither lose them nor use them twice."""
    if not taken:
        return
    joined = await session.scalars(
        update(TurnRow)
        .where(TurnRow.id.in_(taken), TurnRow.state == "waiting")
        .values(state="running", joined_to=job, body=None, started_at=func.now())
        .returning(TurnRow.id)
    )
    if set(joined) != set(taken):
        raise TakenBackError


async def go_on_after(session: AsyncSession, conversation_id: uuid.UUID) -> uuid.UUID:
    """Part of the save of the user's answer: the turn that acts on it is in the line."""
    turn = uuid.uuid4()
    await session.execute(
        insert(TurnRow).values(
            id=turn, conversation_id=conversation_id, origin=ANSWER, digest=ANSWER
        )
    )
    return turn


async def _end(session: AsyncSession, job: uuid.UUID, state: Ended) -> None:
    temporary = select(Conversation.id).where(Conversation.temporary)
    await session.execute(  # a temporary chat leaves nothing behind (ADR 0065)
        delete(TurnRow).where(_with_joined(job), TurnRow.conversation_id.in_(temporary))
    )
    await session.execute(
        update(TurnRow).where(_with_joined(job)).values(state=state, body=None, ended_at=func.now())
    )


class Turns:
    def __init__(self, engine: AsyncEngine) -> None:
        self._sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def add(
        self,
        conversation_id: uuid.UUID,
        turn: uuid.UUID,
        origin: str,
        asked: Asked | None,
        *,
        busy: bool = False,
        later: bool = False,
    ) -> tuple[Job, bool]:
        """Save a message or job at the end of its chat's line. Returns it, and True when it is
        new: the same id again (an app that never heard "got it") is the one that is here.
        ``asked`` None: the chat's last turn goes on; one that already waits or runs is it, and
        while another one runs (``busy``) there is nothing to go on with.
        Raises ``KeyError`` when the chat is gone."""
        digest = asked.digest() if asked is not None else RESUME
        async with self._sessions.begin() as session:
            # One at a time per chat: what is counted and what starts next cannot change here.
            if await session.get(Conversation, conversation_id, with_for_update=True) is None:
                msg = f"no conversation {conversation_id}"
                raise KeyError(msg)
            here = await session.get(TurnRow, turn)
            if here is not None:
                if here.conversation_id != conversation_id or here.digest != digest:
                    msg = "This message's id was already used for another message."
                    raise NotTheSameMessageError(msg)
                return Job.of(here), False
            waiting = await self._open(session, conversation_id)
            if asked is None:
                if same := next((r for r in waiting if r.origin in GOES_ON), None):
                    return Job.of(same), False
                if busy:
                    raise BusyError(str(conversation_id))
            if sum(r.state == "waiting" for r in waiting) >= MAX_WAITING:
                msg = (
                    f"{MAX_WAITING} messages already wait in this chat. Send this one when "
                    "Enzo has caught up."
                )
                raise LineFullError(msg)
            await session.execute(
                delete(TurnRow).where(
                    TurnRow.conversation_id == conversation_id,
                    TurnRow.ended_at < func.now() - KEPT_FOR,
                )
            )
            added = await session.scalars(
                insert(TurnRow)
                .values(
                    id=turn,
                    conversation_id=conversation_id,
                    origin=origin,
                    body=asked.body() if asked is not None else None,
                    digest=digest,
                    later=later,
                )
                .returning(TurnRow)
            )
            return Job.of(added.one()), True

    async def _open(self, session: AsyncSession, conversation_id: uuid.UUID) -> list[TurnRow]:
        rows = await session.scalars(
            select(TurnRow)
            .where(
                TurnRow.conversation_id == conversation_id,
                TurnRow.state.in_(("waiting", "running")),
            )
            .order_by(TurnRow.seq)
        )
        return list(rows)

    async def sent_meanwhile(self, conversation_id: uuid.UUID) -> list[Job]:
        """The user's messages that wait to join the turn that runs, in order. One that is to go
        later holds back nothing: what was added to this job is about this job."""
        async with self._sessions() as session:
            found = []
            for row in await self._open(session, conversation_id):
                if row.state == "waiting" and row.origin == "user" and not row.later:
                    found.append(Job.of(row))
            return found

    async def waiting(self, conversation_id: uuid.UUID) -> list[Job]:
        """The user's messages that wait here, in the order they will go."""
        async with self._sessions() as session:
            rows = await self._open(session, conversation_id)
            return [Job.of(r) for r in _in_order(r for r in rows if _takeable(r))]

    async def take_back(self, conversation_id: uuid.UUID, turn: uuid.UUID) -> Asked | None:
        """Remove a message that still waits, and return it. None: it went already."""
        async with self._sessions.begin() as session:
            body = await session.scalar(
                delete(TurnRow).where(*_waits(conversation_id, turn)).returning(TurnRow.body)
            )
            return Asked.of(body) if body is not None else None

    async def clear(self, conversation_id: uuid.UUID) -> None:
        """Nothing that waits here goes any more; what runs goes on."""
        async with self._sessions.begin() as session:
            await session.get(Conversation, conversation_id, with_for_update=True)
            await session.execute(
                delete(TurnRow).where(
                    TurnRow.conversation_id == conversation_id, TurnRow.state == "waiting"
                )
            )

    async def change(
        self,
        conversation_id: uuid.UUID,
        turn: uuid.UUID,
        *,
        text: str | None = None,
        later: bool | None = None,
    ) -> bool:
        """Change a message that still waits. False: it went already."""
        async with self._sessions.begin() as session:
            row = await session.scalar(
                select(TurnRow).where(*_waits(conversation_id, turn)).with_for_update()
            )
            if row is None or row.body is None:
                return False
            if text is not None:
                asked = replace(Asked.of(row.body), text=text)
                row.body, row.digest = asked.body(), asked.digest()
            if later is not None:
                row.later = later
            return True

    async def reorder(self, conversation_id: uuid.UUID, order: Sequence[uuid.UUID]) -> None:
        """Put the messages that still wait in this order. One put behind a message that goes
        later goes later too. One that is not named was not moved: the window that asks had not
        heard of it yet, so it still goes when it was sent to go."""
        async with self._sessions.begin() as session:
            await session.get(Conversation, conversation_id, with_for_update=True)
            open_rows = await self._open(session, conversation_id)
            rows = _in_order(r for r in open_rows if _takeable(r))
            places = sorted(r.seq for r in rows)
            at = {turn: n for n, turn in enumerate(order)}
            named = sorted((r for r in rows if r.id in at), key=lambda r: at[r.id])
            others = [r for r in rows if r.id not in at]
            joins = list(takewhile(lambda r: not r.later, named))
            rows = [
                *joins,
                *(r for r in others if not r.later),
                *named[len(joins) :],
                *(r for r in others if r.later),
            ]
            later = False
            for row, place in zip(rows, places, strict=True):
                later = later or row.later
                row.seq, row.later = place, later

    async def start_next(self, conversation_id: uuid.UUID, card: datetime | None = None) -> Next:
        """Start what comes next in a chat where nothing runs: what a crash cut, then the turn
        that goes on, then the user's messages (all that wait, as one, ADR 0060), then Enzo's
        own work. ``card``: when the newest open card was asked. What came before it waits for
        its answer; a message sent since means the user moved on (#39)."""
        async with self._sessions.begin() as session:
            await session.get(Conversation, conversation_id, with_for_update=True)
            waiting = []
            for row in await self._open(session, conversation_id):
                if row.state == "waiting":
                    waiting.append(row)
                else:  # nothing runs here: its end could not be saved
                    row.state, row.body, row.ended_at = "failed", None, datetime.now(UTC)
            go = _pick(waiting, card)
            if not go:
                return Next(None, waiting=len(waiting))
            lead, *others = go
            fresh = lead.started_at is None
            for row in go:
                row.state, row.started_at = "running", row.started_at or datetime.now(UTC)
            for row in others:
                row.joined_to = lead.id
            job = Job.of(lead)
            asked = [Asked.of(r.body) for r in go if r.body is not None]
            if others and asked:
                job = replace(job, asked=_together(asked))
            return Next(job, tuple(r.id for r in others), len(waiting) - len(go), fresh)

    async def end(self, job: uuid.UUID, state: Ended) -> None:
        async with self._sessions.begin() as session:
            await _end(session, job, state)

    async def pause(self, jobs: Collection[uuid.UUID]) -> None:
        """Enzo closes in an orderly way: these go on at the next start, and it is no crash."""
        async with self._sessions.begin() as session:
            await session.execute(
                update(TurnRow)
                .where(TurnRow.id.in_(jobs), TurnRow.state == "running")
                .values(state="waiting")
            )

    async def recover(self) -> list[Job]:
        """At a start: everything that waits, oldest first. What was running waits again, one
        crash richer: counted before anything goes on, so a crash in going on counts too."""
        async with self._sessions.begin() as session:
            await session.execute(delete(TurnRow).where(TurnRow.ended_at < func.now() - KEPT_FOR))
            await session.execute(
                update(TurnRow)
                .where(TurnRow.state == "running")
                .values(state="waiting", crashes=TurnRow.crashes + 1)
            )
            rows = await session.scalars(
                select(TurnRow).where(TurnRow.state == "waiting").order_by(TurnRow.seq)
            )
            return [Job.of(r) for r in rows if r.joined_to is None]


def _takeable(row: TurnRow) -> bool:
    """It is the user's, and nothing has been done with it yet."""
    return row.origin == "user" and row.state == "waiting" and row.started_at is None


def _waits(conversation_id: uuid.UUID, turn: uuid.UUID) -> tuple[ColumnElement[bool], ...]:
    """``_takeable`` for one row, as conditions: taking it back and starting it never both win."""
    return (
        TurnRow.id == turn,
        TurnRow.conversation_id == conversation_id,
        TurnRow.origin == "user",
        TurnRow.state == "waiting",
        TurnRow.started_at.is_(None),
    )


def _pick(waiting: Sequence[TurnRow], card: datetime | None) -> list[TurnRow]:
    """The rows that go now: the first is the turn, the others are messages that go with it."""
    first = [r for r in waiting if r.started_at is not None and r.joined_to is None]
    first = first or [r for r in waiting if r.origin in GOES_ON]
    if first:  # messages that had joined a turn that was cut still go with it
        return [first[0], *(r for r in waiting if r.joined_to == first[0].id)]
    if card is not None and not any(r.created_at > card for r in waiting if r.origin != "handoff"):
        return []
    typed = _in_order(r for r in waiting if r.origin == "user")
    if typed and typed[0].later:  # a job of its own
        return typed[:1]
    typed = list(takewhile(lambda r: not r.later, typed))
    if not typed:
        return [r for r in waiting if card is None or r.created_at > card][:1]
    # Only from one app: what a script sent never runs on what the user approved (ADR 0075).
    return [r for r in typed if _device(r) == _device(typed[0])]


def _in_order(rows: Iterable[TurnRow]) -> list[TurnRow]:
    """The order they go in: what was added to the job that runs, then what goes later."""
    return sorted(rows, key=lambda r: r.later)


def _device(row: TurnRow) -> str | None:
    return (row.body or {}).get("device")


def _together(asked: Sequence[Asked]) -> Asked:
    """Messages that waited together, as one (ADR 0060): sent when the last one was."""
    return replace(
        asked[-1],
        text="\n\n".join(a.text for a in asked if a.text.strip()),
        images=tuple(dict.fromkeys(i for a in asked for i in a.images)),
    )
