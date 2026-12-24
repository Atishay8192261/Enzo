"""``GET /usage``: what Enzo spent on models across every chat (spec §13): today, this week and
the window, by day, model and chat, and how much of it Enzo spent on its own.

From the brain-call ledger. Per chat and per reply, see ``usage.py`` (#49).
"""

import uuid
from collections import defaultdict
from collections.abc import Iterable, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Protocol
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, HTTPException, Query, params
from pydantic import BaseModel, Field

from enzo.agent.service import ConversationService
from enzo.gateway.conversations import ServiceDep
from enzo.store.repository import SpentCall

#: The chats listed, most spent first.
TOP_CHATS = 8
MAX_LIMIT_USD = 1000


class _Call(Protocol):
    @property
    def billing(self) -> str: ...
    @property
    def cost_usd(self) -> float | Decimal | None: ...
    @property
    def api_cost_usd(self) -> float | Decimal | None: ...
    @property
    def input_tokens(self) -> int: ...
    @property
    def output_tokens(self) -> int: ...
    @property
    def cached_input_tokens(self) -> int: ...
    @property
    def outcome(self) -> str: ...


class SpendOut(BaseModel):
    """What a set of calls cost. An unpriced call never hides the rest: it is counted apart,
    never shown as $0 (spec §1.3.5)."""

    #: Calls paid per token on the user's own keys, at published prices.
    cost_usd: float = 0.0
    #: Calls on a key with no published price: their cost is unknown.
    unpriced: int = 0
    #: Calls paid by the user's ChatGPT plan (no per-token cost).
    plan_calls: int = 0
    #: What those plan calls would have cost on an API key (#92), where a price is known.
    plan_estimate_usd: float = 0.0
    #: Plan calls that answered but have no estimate (made before estimates were kept, or with
    #: no published price): the estimate leaves them out, so it must never read as their total.
    plan_unestimated: int = 0
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cached_input_tokens: int = 0


class DaySpendOut(BaseModel):
    day: date
    spend: SpendOut


class ModelSpendOut(BaseModel):
    model: str
    provider: str
    spend: SpendOut


class ChatSpendOut(BaseModel):
    #: None: the chat was deleted for good (its calls kept no chat).
    id: uuid.UUID | None
    #: None when untitled or deleted.
    title: str | None
    #: Deleted or in the trash: the apps say "A deleted chat", never its name.
    deleted: bool
    #: A temporary chat (ADR 0065): the apps say "A temporary chat", never its name.
    temporary: bool
    #: Started by Enzo on its own (a scheduled task, a watch, a helper).
    by_enzo: bool
    #: How many chats the row holds. Deleted chats are one row, and so are temporary ones:
    #: rows that would all read alike tell the user nothing (chats deleted for good count as one).
    chats: int = 1
    spend: SpendOut


class SpendingOut(BaseModel):
    zone: str
    days: int
    today: SpendOut
    #: Today and the six days before it.
    week: SpendOut
    #: The whole window: ``days`` days, today included.
    total: SpendOut
    #: In chats Enzo started on its own.
    by_enzo: SpendOut
    #: Newest first; only days with calls.
    per_day: list[DaySpendOut]
    #: Most spent first.
    per_model: list[ModelSpendOut]
    #: The chats that cost the most, most first.
    top_chats: list[ChatSpendOut]


def spend_of(calls: Iterable[_Call]) -> SpendOut:
    out = SpendOut()
    for c in calls:
        out.calls += 1
        out.input_tokens += c.input_tokens
        out.output_tokens += c.output_tokens
        out.cached_input_tokens += c.cached_input_tokens
        if c.billing == "plan":
            out.plan_calls += 1
            if c.api_cost_usd is not None:
                out.plan_estimate_usd += float(c.api_cost_usd)
            elif c.outcome == "ok":
                out.plan_unestimated += 1
        elif c.cost_usd is None:
            out.unpriced += 1
        else:
            out.cost_usd += float(c.cost_usd)
    return out


def _weight(s: SpendOut) -> tuple[float, int]:
    """Most spent first: money (a plan's estimate counts), then tokens."""
    return (s.cost_usd + s.plan_estimate_usd, s.input_tokens + s.output_tokens)


def _top(chats: list[ChatSpendOut]) -> list[ChatSpendOut]:
    """The chats that cost most, plus the rows of chats never shown by name (temporary,
    deleted): those sit beside the named ones, never taking one's place."""
    ranked = sorted(chats, key=lambda c: _weight(c.spend), reverse=True)
    named = [c for c in ranked if c.id is not None][:TOP_CHATS]
    return [c for c in ranked if c.id is None or c in named]


def spending(calls: Sequence[SpentCall], now: datetime, tz: ZoneInfo, days: int) -> SpendingOut:
    """``calls``: those of the last ``days`` days in the user's zone, today included."""
    today = now.astimezone(tz).date()
    week_start = today - timedelta(days=6)
    dated = [(c, c.call.started_at.astimezone(tz).date()) for c in calls]
    per_day: dict[date, list[SpentCall]] = defaultdict(list)
    per_model: dict[tuple[str, str], list[SpentCall]] = defaultdict(list)
    per_chat: dict[uuid.UUID | str | None, list[SpentCall]] = defaultdict(list)
    for c, day in dated:
        per_day[day].append(c)
        per_model[(c.call.model, c.call.provider)].append(c)
        per_chat["deleted" if c.deleted else "temporary" if c.temporary else c.chat].append(c)

    def spent(of: Iterable[SpentCall]) -> SpendOut:
        return spend_of(c.call for c in of)

    models = [
        ModelSpendOut(model=m, provider=p, spend=spent(cs)) for (m, p), cs in per_model.items()
    ]
    chats = [
        ChatSpendOut(
            id=None if isinstance(key, str) else key,
            title=cs[0].title,
            by_enzo=all(c.by_enzo for c in cs),
            deleted=cs[0].deleted,
            temporary=cs[0].temporary,
            chats=len({c.chat for c in cs}),
            spend=spent(cs),
        )
        for key, cs in per_chat.items()
    ]
    return SpendingOut(
        zone=tz.key,
        days=days,
        today=spent(c for c, day in dated if day == today),
        week=spent(c for c, day in dated if day >= week_start),
        total=spent(calls),
        by_enzo=spent(c for c in calls if c.by_enzo),
        per_day=[
            DaySpendOut(day=d, spend=spent(per_day[d])) for d in sorted(per_day, reverse=True)
        ],
        per_model=sorted(models, key=lambda m: _weight(m.spend), reverse=True),
        top_chats=_top(chats),
    )


def window(instant: datetime, tz: ZoneInfo, days: int) -> tuple[datetime, datetime]:
    """The calls to count at ``instant``: from midnight ``days - 1`` days ago in ``tz`` to now."""
    today = instant.astimezone(tz).date()
    since = datetime.combine(today - timedelta(days=days - 1), datetime.min.time(), tz)
    # The end is worked out in UTC: local arithmetic drops ``fold`` and, in the hour clocks
    # repeat in autumn, would end an hour early.
    return since, instant.astimezone(UTC) + timedelta(seconds=1)


class DailyLimitIn(BaseModel):
    #: USD a day; null turns the limit off.
    daily_usd: float | None = Field(ge=0, le=MAX_LIMIT_USD)


class DailyLimitOut(BaseModel):
    #: None: no limit.
    daily_usd: float | None
    #: Today's limit, with what a yes on the card added.
    today_usd: float | None
    spent_usd: float


async def _limit(s: ConversationService) -> DailyLimitOut:
    limit = s.limit
    if limit is None:
        return DailyLimitOut(daily_usd=None, today_usd=None, spent_usd=0)
    return DailyLimitOut(
        daily_usd=limit.daily_usd, today_usd=limit.today_usd(), spent_usd=await limit.spent()
    )


def spending_routes(auth: params.Depends) -> APIRouter:
    router = APIRouter(prefix="/usage", tags=["usage"], dependencies=[auth])

    @router.get("")
    async def spent(
        s: ServiceDep,
        zone: Annotated[str, Query(min_length=1, max_length=64)] = "UTC",
        days: Annotated[int, Query(ge=1, le=90)] = 30,
    ) -> SpendingOut:
        """What Enzo spent on models across every chat. ``zone``: the user's time zone, so a
        day ends at their midnight."""
        try:
            tz = ZoneInfo(zone)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise HTTPException(422, "Unknown time zone.") from exc
        instant = datetime.now(UTC)
        since, until = window(instant, tz, days)
        calls = await s.store.calls_between(since, until)
        return spending(calls, instant.astimezone(tz), tz, days)

    @router.get("/limit")
    async def limit(s: ServiceDep) -> DailyLimitOut:
        """The most Enzo spends on models in a day before it asks (ADR 0125)."""
        return await _limit(s)

    @router.put("/limit")
    async def set_limit(body: DailyLimitIn, s: ServiceDep) -> DailyLimitOut:
        if s.limit is not None:
            s.limit.set_daily(body.daily_usd)
        return await _limit(s)

    return router
