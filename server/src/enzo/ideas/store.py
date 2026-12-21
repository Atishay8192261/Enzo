"""Ideas (ADR 0059): things to do some day, as records.

Two kinds, side by side:

- **The user's own** ("idea: learn to make sourdough"): something to try, read, buy, make or do,
  with no date (that is a reminder) and no target (that is a goal).
- **Enzo's suggestions**, each with why: a playbook it noticed the user would want (the coach,
  ADR 0050), or something specific it noticed while working.

An idea is open until the user starts it (a new chat with it in the message box) or dismisses it.
The rules hold here, for every caller:

- **Never secrets** (spec §11.2): the text, the reason and the ask behind it pass the memory guard.
- **Once.** The same open idea is kept once; a playbook like one already suggested (open, started
  or dismissed) is never suggested again.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from enzo.context import current_conversation
from enzo.memory.guard import secret_reason
from enzo.store.schema import Conversation, IdeaRow

type Source = Literal["user", "enzo"]
type Status = Literal["open", "started", "dismissed"]

TEXT_CHARS = 300
WHY_CHARS = 300
#: Closed ideas listed at most.
CLOSED_SHOWN = 50


class IdeaRefusedError(Exception):
    """A plain-language reason an idea was not kept or changed, for the brain or the app."""


@dataclass(frozen=True, slots=True)
class Idea:
    id: int
    text: str
    why: str | None
    source: Source
    status: Status
    created_at: datetime
    closed_at: datetime | None
    #: The chat it came from, when it still exists.
    conversation_id: uuid.UUID | None
    #: A playbook the coach suggested: the repeated ask behind it (ADR 0050).
    ask: str | None = None


class Ideas:
    def __init__(self, engine: AsyncEngine) -> None:
        self._sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def add(
        self, text: str, source: Source, why: str | None = None, ask: str | None = None
    ) -> Idea:
        """Keep an idea; the same open one is returned instead of kept twice."""
        text = _one_line(text)
        why = _one_line(why) if why else None
        if not text:
            raise IdeaRefusedError("an idea needs some words")
        if len(text) > TEXT_CHARS or (why and len(why) > WHY_CHARS):
            raise IdeaRefusedError(f"keep it short: at most {TEXT_CHARS} characters")
        for words in (text, why or "", ask or ""):
            if reason := secret_reason(words):
                raise IdeaRefusedError(f"not kept: {reason}, and secrets are never kept")
        chat = current_conversation()
        async with self._sessions.begin() as session:
            same = await session.scalar(
                select(IdeaRow).where(IdeaRow.status == "open", IdeaRow.text.ilike(_exact(text)))
            )
            if same is not None:
                return _idea(same)
            if chat is not None and await session.get(Conversation, chat) is None:
                chat = None
            row = IdeaRow(text=text, why=why, source=source, ask=ask, conversation_id=chat)
            session.add(row)
            await session.flush()
            await session.refresh(row)
            return _idea(row)

    async def open(self) -> list[Idea]:
        """Open ideas, newest first."""
        async with self._sessions() as session:
            rows = await session.scalars(
                select(IdeaRow)
                .where(IdeaRow.status == "open")
                .order_by(IdeaRow.created_at.desc(), IdeaRow.id.desc())
            )
            return [_idea(r) for r in rows]

    async def closed(self) -> list[Idea]:
        """Started and dismissed ideas, most recently closed first."""
        async with self._sessions() as session:
            rows = await session.scalars(
                select(IdeaRow)
                .where(IdeaRow.status != "open")
                .order_by(IdeaRow.closed_at.desc(), IdeaRow.id.desc())
                .limit(CLOSED_SHOWN)
            )
            return [_idea(r) for r in rows]

    async def close(self, idea: int, status: Literal["started", "dismissed"]) -> Idea:
        """Started (the user is doing it) or dismissed (not wanted). Closing twice keeps the
        first outcome."""
        async with self._sessions.begin() as session:
            await session.execute(
                update(IdeaRow)
                .where(IdeaRow.id == idea, IdeaRow.status == "open")
                .values(status=status, closed_at=datetime.now(UTC))
            )
            row = await session.get(IdeaRow, idea)
            if row is None:
                raise IdeaRefusedError(f"there is no idea #{idea}")
            await session.refresh(row)
            return _idea(row)

    async def asks(self) -> list[str]:
        """The asks behind every playbook Enzo has suggested, whatever became of it."""
        async with self._sessions() as session:
            found = await session.scalars(select(IdeaRow.ask).where(IdeaRow.ask.is_not(None)))
            return [a for a in found if a is not None]


def _one_line(text: str) -> str:
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())


def _exact(text: str) -> str:
    """``text`` as an ILIKE pattern that matches only itself (any letter case)."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _idea(row: IdeaRow) -> Idea:
    return Idea(
        id=row.id,
        text=row.text,
        why=row.why,
        source=row.source,  # type: ignore[arg-type]  # the table's check keeps it a Source
        status=row.status,  # type: ignore[arg-type]  # the table's check keeps it a Status
        created_at=row.created_at,
        closed_at=row.closed_at,
        conversation_id=row.conversation_id,
        ask=row.ask,
    )
