"""The most Enzo spends on models in a day before it asks (ADR 0125).

Every turn, a helper's, a repeating task's and a workflow step's too, looks here before each call
to a model. Past the limit the turn pauses on a card, with all its work saved. A yes lets it
spend as much again today; a no ends the turn there. Only money counts: calls on the user's own
keys, at published prices. A ChatGPT plan has no price per call, so it never reaches the limit.
"""

import json
import logging
import uuid
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine

from enzo.accounts.vault import write_private
from enzo.brain.models import Message, ToolCall, ToolResult
from enzo.store.schema import BrainCallRow
from enzo.tools.registry import tool

log = logging.getLogger(__name__)

DEFAULT_DAILY_USD = 5.0
GO_ON = "spend_more_today"
#: How many questions are remembered: one is asked per paused chat or task.
KEPT = 500
STOPPED = (
    "I stopped at your spending limit for today. What I did so far is kept. Raise the limit in "
    "Settings, Spending, or write to me tomorrow."
)


@dataclass(slots=True)
class _Kept:
    #: USD a day; None: no limit.
    daily_usd: float | None = DEFAULT_DAILY_USD
    #: What the user's yes added, and the day it counts for.
    more_usd: float = 0.0
    more_on: str = ""
    #: The questions Enzo put, by their id: the exact figures shown, and whether a yes was used.
    asked: dict[str, dict[str, str | bool]] = field(default_factory=dict)


class SpendMore(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: This ask's own id: a no to one ask is not a no to the next.
    ask: str
    spent_usd: float
    limit_usd: float
    more_usd: float


class SpendingMore(BaseModel):
    limit_today_usd: float


def _dollars(usd: float) -> str:
    return f"${usd:.2f}"


def _card(p: SpendMore) -> str:
    return (
        f"Spend up to {_dollars(p.more_usd)} more today? Enzo has spent {_dollars(p.spent_usd)}, "
        f"and your limit for today is {_dollars(p.limit_usd)}"
    )


class SpendingLimit:
    def __init__(self, engine: AsyncEngine, file: Path) -> None:
        self._engine = engine
        self._file = file
        #: Counts what plan calls would have cost too: only for a test with no paid key.
        self.count_plan = False

        @tool(
            name=GO_ON,
            description="Enzo's own question at the user's daily spending limit.",
            requires_approval=True,
            summary=_card,
            activity=lambda _: "Going on past today's spending limit",
            always_asks="it goes past your spending limit",
        )
        async def go_on(p: SpendMore) -> SpendingMore:
            return SpendingMore(limit_today_usd=self._add(p))

        #: Never offered to a model: it runs only for a call that ``ask`` made (``put``).
        self.tool = go_on

    def put(self, call: ToolCall) -> bool:
        """This call is a question ``ask`` put, with its own figures. A model that makes the call
        itself, with any numbers, is told there is no such tool."""
        ask = call.id.removeprefix("call_")
        mine = self._read().asked.get(ask)
        return call.name == GO_ON and mine is not None and mine["shown"] == call.arguments_json

    def said_no(self, message: Message) -> bool:
        """The user answered a question that ``ask`` put with a no."""
        asked = self._read().asked
        return any(
            isinstance(p, ToolResult)
            and p.name == GO_ON
            and p.is_error
            and p.call_id.removeprefix("call_") in asked
            for p in message.parts
        )

    def _read(self) -> _Kept:
        try:
            return _Kept(**json.loads(self._file.read_text(encoding="utf-8")))
        except FileNotFoundError:
            return _Kept()
        except (OSError, ValueError, TypeError):  # damaged: the default holds, never "no limit"
            log.warning("spending.limit_unreadable")
            return _Kept()

    def _write(self, kept: _Kept) -> None:
        self._file.parent.mkdir(parents=True, exist_ok=True)
        write_private(self._file, json.dumps(asdict(kept)))

    def _add(self, p: SpendMore) -> float:
        """What the yes to one question adds, from the figures Enzo kept, once."""
        kept, today = self._read(), _today().isoformat()
        question = kept.asked.get(p.ask)
        if question is None:
            raise ValueError("Enzo did not ask this")
        if not question["used"]:
            more = SpendMore.model_validate_json(str(question["shown"])).more_usd
            kept.more_usd = more + (kept.more_usd if kept.more_on == today else 0)
            kept.more_on = today
            question["used"] = True
            self._write(kept)
            log.info("spending.more", extra={"more_usd": kept.more_usd})
        return (kept.daily_usd or 0) + kept.more_usd

    @property
    def daily_usd(self) -> float | None:
        return self._read().daily_usd

    def set_daily(self, usd: float | None) -> None:
        kept = self._read()
        kept.daily_usd = usd
        self._write(kept)
        log.info("spending.limit_set", extra={"daily_usd": usd})

    def today_usd(self) -> float | None:
        """Today's limit, with what the user added; None: no limit."""
        kept = self._read()
        if kept.daily_usd is None:
            return None
        return kept.daily_usd + (kept.more_usd if kept.more_on == _today().isoformat() else 0)

    async def spent(self) -> float:
        """What today's calls cost, from this computer's midnight."""
        midnight = datetime.combine(_today(), datetime.min.time()).astimezone()
        paid = func.coalesce(BrainCallRow.cost_usd, 0)
        cost = paid + func.coalesce(BrainCallRow.api_cost_usd, 0) if self.count_plan else paid
        query = select(func.sum(cost)).where(BrainCallRow.started_at >= midnight)
        async with self._engine.connect() as conn:
            return float(await conn.scalar(query) or Decimal(0))

    async def ask(self) -> ToolCall | None:
        """The question to put before the next model call; None while today's limit holds."""
        limit = self.today_usd()
        if limit is None or (spent := await self.spent()) < limit:
            return None
        params = SpendMore(
            ask=uuid.uuid4().hex,
            spent_usd=spent,
            limit_usd=limit,
            more_usd=self.daily_usd or DEFAULT_DAILY_USD,
        )
        shown = params.model_dump_json()
        kept = self._read()
        kept.asked[params.ask] = {"shown": shown, "used": False}
        for oldest in list(kept.asked)[:-KEPT]:
            del kept.asked[oldest]
        self._write(kept)
        log.info("spending.limit_reached", extra={"spent_usd": spent, "limit_usd": limit})
        return ToolCall(id=f"call_{params.ask}", name=GO_ON, arguments_json=shown)


def _today() -> date:
    return datetime.now().astimezone().date()
