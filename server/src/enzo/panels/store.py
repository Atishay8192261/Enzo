"""Panels as records (ADR 0101): what the user asked for, how often, and what the last good run
showed. A panel is a ``preview`` until the user says yes with its token; a refresh that did not
work leaves its last blocks and says why."""

import logging
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from enzo.memory.guard import secret_reason
from enzo.panels.blocks import Block, dump_blocks, validate_blocks
from enzo.store.schema import PanelRow

log = logging.getLogger("enzo.panels")

type Every = Literal["hourly", "daily", "weekdays", "weekly"]
type State = Literal["preview", "on", "failed"]

EVERY_WORDS: dict[Every, str] = {
    "hourly": "every hour",
    "daily": "every day",
    "weekdays": "every weekday",
    "weekly": "every week",
}
TITLE_CHARS = 40
PROMPT_CHARS = 400


class PanelRefusedError(Exception):
    """A plain-language reason a panel was not made or changed."""


@dataclass(frozen=True, slots=True)
class Panel:
    id: int
    title: str
    icon: str
    prompt: str
    every: Every
    position: int
    blocks: list[Block] | None
    refreshed_at: datetime | None
    state: State
    reason: str | None
    chat_id: uuid.UUID | None
    hidden: bool
    preview_token: str | None
    job_id: int | None
    created_at: datetime

    @property
    def added(self) -> bool:
        """The user said yes: it refreshes on its schedule and shows on Home."""
        return self.preview_token is None


class Panels:
    def __init__(self, engine: AsyncEngine) -> None:
        self._sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def create(self, title: str, icon: str, prompt: str, every: Every) -> Panel:
        """A new preview: nothing is scheduled until the user says yes."""
        words = " ".join(prompt.split())
        for what in (title, words):
            if reason := secret_reason(what):
                msg = f"Not saved: {reason}, and Enzo never keeps those."
                raise PanelRefusedError(msg)
        async with self._sessions.begin() as session:
            row = PanelRow(
                title=" ".join(title.split())[:TITLE_CHARS],
                icon=icon,
                prompt=words,
                every=every,
                state="preview",
                preview_token=secrets.token_urlsafe(16),
            )
            session.add(row)
            await session.flush()
            made = _panel(row)
        log.info("panel.made", extra={"panel": made.id, "every": every})
        return made

    async def get(self, panel_id: int) -> Panel | None:
        async with self._sessions() as session:
            row = await session.get(PanelRow, panel_id)
            return _panel(row) if row is not None else None

    async def by_chat(self, chat_id: uuid.UUID) -> Panel | None:
        return await self._one(PanelRow.chat_id == chat_id)

    async def by_job(self, job_id: int) -> Panel | None:
        return await self._one(PanelRow.job_id == job_id)

    async def listed(self) -> list[Panel]:
        """The panels the user added, in their order."""
        return await self._many(PanelRow.preview_token.is_(None))

    async def previews(self, since: datetime) -> list[Panel]:
        """Previews filled since then, still waiting for their yes, newest first."""
        found = await self._many(
            PanelRow.preview_token.is_not(None),
            PanelRow.state == "preview",
            PanelRow.created_at >= since,
            order=(PanelRow.id.desc(),),
        )
        return [p for p in found if p.blocks]

    async def set_chat(self, panel_id: int, chat_id: uuid.UUID) -> None:
        async with self._sessions.begin() as session:
            row = await session.get(PanelRow, panel_id, with_for_update=True)
            if row is not None:
                row.chat_id = chat_id

    async def show(self, panel_id: int, raw: object) -> Panel:
        """Keep what a run showed. Blocks that fail the schema raise ``ValueError`` (the run
        reads it and may fix them); nothing is stored then, and the old blocks stay."""
        blocks = validate_blocks(raw)  # a ValidationError is a ValueError
        async with self._sessions.begin() as session:
            row = await self._require(session, panel_id)
            row.blocks = dump_blocks(blocks)
            row.refreshed_at = datetime.now(UTC)
            row.reason = None
            row.state = "preview" if row.preview_token is not None else "on"
            return _panel(row)

    async def fail(self, panel_id: int, reason: str) -> Panel | None:
        """A run ended without good blocks: the last ones stay, and the reason shows."""
        async with self._sessions.begin() as session:
            row = await session.get(PanelRow, panel_id, with_for_update=True)
            if row is None:
                return None
            row.state, row.reason = "failed", " ".join(reason.split())[:200]
            return _panel(row)

    async def add(self, panel_id: int, token: str, job_id: int) -> Panel:
        """The user's yes: only a preview with blocks and the token it showed turns on."""
        async with self._sessions.begin() as session:
            row = await self._require(session, panel_id)
            self._check_yes(row, token)
            last = await session.scalar(
                select(func.max(PanelRow.position)).where(PanelRow.preview_token.is_(None))
            )
            row.preview_token, row.state, row.job_id = None, "on", job_id
            row.position = (last or 0) + 1
            return _panel(row)

    @staticmethod
    def _check_yes(row: PanelRow, token: str) -> None:
        if row.preview_token is None or not secrets.compare_digest(
            row.preview_token.encode(), token.encode()
        ):
            msg = "That is not the preview the user saw: make a new preview and ask again."
            raise PanelRefusedError(msg)
        if row.state != "preview" or not row.blocks:
            msg = "That preview has nothing to show yet, so it cannot be added."
            raise PanelRefusedError(msg)

    async def check_yes(self, panel_id: int, token: str) -> Panel:
        """Refuse now (before a job is made) if the yes would not hold."""
        async with self._sessions() as session:
            row = await self._require(session, panel_id)
            self._check_yes(row, token)
            return _panel(row)

    async def set_job(self, panel_id: int, job_id: int) -> None:
        async with self._sessions.begin() as session:
            row = await self._require(session, panel_id)
            row.job_id = job_id

    async def move(self, panel_id: int, direction: Literal["up", "down"]) -> Panel:
        """Swap places with the neighbour above or below; at the end, nothing changes."""
        async with self._sessions.begin() as session:
            rows = list(
                await session.scalars(
                    select(PanelRow)
                    .where(PanelRow.preview_token.is_(None))
                    .order_by(PanelRow.position, PanelRow.id)
                    .with_for_update()
                )
            )
            at = next((i for i, r in enumerate(rows) if r.id == panel_id), None)
            if at is None:
                msg = f"There is no panel {panel_id} on Home."
                raise PanelRefusedError(msg)
            other = at - 1 if direction == "up" else at + 1
            if 0 <= other < len(rows):
                rows[at], rows[other] = rows[other], rows[at]
                for position, row in enumerate(rows, start=1):
                    row.position = position
            return _panel(next(r for r in rows if r.id == panel_id))

    async def set_hidden(self, panel_id: int, *, hidden: bool) -> Panel:
        async with self._sessions.begin() as session:
            row = await self._require(session, panel_id)
            row.hidden = hidden
            return _panel(row)

    async def delete(self, panel_id: int) -> Panel:
        async with self._sessions.begin() as session:
            row = await self._require(session, panel_id)
            gone = _panel(row)
            await session.delete(row)
        log.info("panel.removed", extra={"panel": panel_id})
        return gone

    async def _one(self, *where: ColumnElement[bool]) -> Panel | None:
        found = await self._many(*where)
        return found[0] if found else None

    async def _many(
        self, *where: ColumnElement[bool], order: tuple[ColumnElement[Any], ...] = ()
    ) -> list[Panel]:
        async with self._sessions() as session:
            rows = await session.scalars(
                select(PanelRow)
                .where(*where)
                .order_by(*(order or (PanelRow.position, PanelRow.id)))
            )
            return [_panel(r) for r in rows]

    @staticmethod
    async def _require(session: AsyncSession, panel_id: int) -> PanelRow:
        row = await session.get(PanelRow, panel_id, with_for_update=True)
        if row is None:
            msg = f"There is no panel {panel_id}."
            raise PanelRefusedError(msg)
        return row


def _panel(row: PanelRow) -> Panel:
    return Panel(
        id=row.id,
        title=row.title,
        icon=row.icon,
        prompt=row.prompt,
        every=row.every,  # type: ignore[arg-type]  # the table's check keeps it an Every
        position=row.position,
        blocks=validate_blocks(row.blocks) if row.blocks else None,
        refreshed_at=row.refreshed_at,
        state=row.state,  # type: ignore[arg-type]  # the table's check keeps it a State
        reason=row.reason,
        chat_id=row.chat_id,
        hidden=row.hidden,
        preview_token=row.preview_token,
        job_id=row.job_id,
        created_at=row.created_at,
    )
