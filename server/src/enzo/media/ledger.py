"""What images and videos cost, and the user's daily limit (spec §7.2.2 Media "with limits";
§1.3.5 cost accounting; ADR 0045).

Every generation Enzo asks a provider for is a row: what was asked, which account and model,
when, in which chat, how it ended, the cost the card showed and what it really cost (unknown is
NULL, never 0). The day is the user's own (their app's time zone, else this computer's).
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, time
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from enzo.context import current_conversation, timezone_var, turn_var
from enzo.schedule.recurrence import local_zone, zone
from enzo.store.schema import MediaGenerationRow, MediaLimitRow


@dataclass(frozen=True, slots=True)
class Generation:
    """One finished request to a provider, for the ledger."""

    kind: str
    maker: str
    provider: str
    model: str
    prompt: str
    started_at: datetime
    latency_ms: float
    outcome: str  # made | blocked | failed
    estimated_usd: Decimal | None
    cost_usd: Decimal | None
    revised_prompt: str | None = None
    path: str | None = None
    image_id: str | None = None
    seconds: int | None = None
    error: str | None = None


@dataclass(frozen=True, slots=True)
class Spent:
    """Today's spending on images and videos."""

    #: What known costs add up to (an unknown cost counts its estimate, if it had one).
    usd: Decimal
    #: How many made today had no known cost and no estimate.
    unknown: int
    #: How many were made today.
    count: int


@dataclass(frozen=True, slots=True)
class Limit:
    #: USD a day; None: no limit.
    daily_usd: Decimal | None
    #: True: the user set it; False: Enzo's default from brains.toml.
    chosen: bool


def day_start(now: datetime | None = None) -> datetime:
    """The start of the user's today, as an aware time."""
    tz = timezone_var.get()
    where = zone(tz) if tz else local_zone()
    local = (now or datetime.now(UTC)).astimezone(where)
    return datetime.combine(local.date(), time(0), tzinfo=where)


class MediaLedger:
    def __init__(self, engine: AsyncEngine, default_daily_usd: float | None) -> None:
        self._sessions = async_sessionmaker(engine, expire_on_commit=False)
        self._default = None if default_daily_usd is None else Decimal(str(default_daily_usd))

    async def record(self, g: Generation) -> int:
        chat: uuid.UUID | None = current_conversation()
        async with self._sessions.begin() as s:
            row = MediaGenerationRow(
                conversation_id=chat,
                turn_id=turn_var.get(),
                kind=g.kind,
                maker=g.maker,
                provider=g.provider,
                model=g.model,
                prompt=g.prompt,
                revised_prompt=g.revised_prompt,
                started_at=g.started_at,
                latency_ms=g.latency_ms,
                outcome=g.outcome,
                estimated_usd=g.estimated_usd,
                cost_usd=g.cost_usd,
                path=g.path,
                image_id=g.image_id,
                seconds=g.seconds,
                error=g.error,
            )
            s.add(row)
            await s.flush()
            return row.id

    async def spent_today(self, now: datetime | None = None) -> Spent:
        since = day_start(now)
        cost = func.coalesce(MediaGenerationRow.cost_usd, MediaGenerationRow.estimated_usd)
        async with self._sessions() as s:
            result = await s.execute(
                select(
                    func.coalesce(func.sum(cost), 0),
                    func.count().filter(cost.is_(None), MediaGenerationRow.outcome == "made"),
                    func.count().filter(MediaGenerationRow.outcome == "made"),
                ).where(MediaGenerationRow.started_at >= since)
            )
            usd, unknown, count = result.one()
        return Spent(Decimal(usd), int(unknown), int(count))

    async def limit(self) -> Limit:
        async with self._sessions() as s:
            row = await s.get(MediaLimitRow, 1)
        if row is None:
            return Limit(self._default, chosen=False)
        return Limit(row.daily_usd, chosen=True)

    async def set_limit(self, daily_usd: Decimal | None) -> Limit:
        async with self._sessions.begin() as s:
            await s.execute(
                insert(MediaLimitRow)
                .values(id=1, daily_usd=daily_usd)
                .on_conflict_do_update(
                    index_elements=[MediaLimitRow.id],
                    set_={"daily_usd": daily_usd, "set_at": func.now()},
                )
            )
        return Limit(daily_usd, chosen=True)

    async def recent(self, limit: int = 20) -> list[MediaGenerationRow]:
        async with self._sessions() as s:
            rows = await s.scalars(
                select(MediaGenerationRow)
                .order_by(MediaGenerationRow.started_at.desc(), MediaGenerationRow.id.desc())
                .limit(limit)
            )
            return list(rows)
