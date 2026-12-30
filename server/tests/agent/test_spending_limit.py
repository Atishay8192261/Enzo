"""The daily spending limit: past it Enzo pauses and asks, everywhere it works (ADR 0125)."""

import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncEngine

from enzo.agent.service import ConversationService
from enzo.brain import Message
from enzo.brain.fake import ScriptedBrain
from enzo.brain.models import ToolCall
from enzo.spending_limit import GO_ON, STOPPED, SpendingLimit, SpendMore
from enzo.store.repository import Store
from enzo.store.schema import BrainCallRow
from tests.gateway.test_api import service
from tests.subagents.fakes import close_all, delegate, drain, rig
from tests.subagents.test_helpers import LAPTOPS, MAIN


class Spent(SpendingLimit):
    """The real limit, with what was spent said by the test."""

    usd = 5.03

    async def spent(self) -> float:
        return self.usd


@pytest.fixture(autouse=True)
async def _helpers_end_with_their_test(store: Store) -> AsyncIterator[None]:
    """Left open, a later test's cleanup asks this test's closed database for them, and the
    connection that opens is never closed."""
    yield
    await close_all()


@pytest.fixture
def limit(store: Store, tmp_path: Path) -> Spent:
    return Spent(store.engine, tmp_path / "spending.json")


async def _answer(svc: ConversationService, chat: uuid.UUID, *, yes: bool) -> str:
    (card,) = await svc.pending_approvals(chat)
    await svc.decide(chat, card.id, approved=yes)
    await drain(await svc.resume(chat))
    return (await svc.store.history(chat))[-1].text


async def test_past_the_limit_no_model_is_asked_until_the_yes(store: Store, limit: Spent) -> None:
    brain = ScriptedBrain([Message.assistant("Hello.")])
    svc = service(store, {"m-main": brain})
    svc.limit = limit
    chat = await store.create_conversation()
    await drain(await svc.send(chat, "hi"))
    (card,) = await svc.pending_approvals(chat)
    assert card.summary == (
        "Spend up to $5.00 more today? Enzo has spent $5.03, and your limit for today is $5.00"
    )
    assert brain.calls == []
    assert await _answer(svc, chat, yes=True) == "Hello."
    assert limit.today_usd() == 10
    assert GO_ON not in [t.name for t in brain.calls[0].tools]  # a model never gets it


async def test_a_no_keeps_the_work_and_asks_no_model(store: Store, limit: Spent) -> None:
    brain = ScriptedBrain([])
    svc = service(store, {"m-main": brain})
    svc.limit = limit
    chat = await store.create_conversation()
    await drain(await svc.send(chat, "hi"))
    assert await _answer(svc, chat, yes=False) == STOPPED
    assert brain.calls == []
    await drain(await svc.send(chat, "and now?"))  # a new message is a new question
    assert len(await svc.pending_approvals(chat)) == 1


async def test_under_the_limit_nothing_is_asked(store: Store, limit: Spent) -> None:
    svc = service(store, {"m-main": ScriptedBrain([Message.assistant("Hello.")])})
    svc.limit = limit
    limit.usd = 4.99
    chat = await store.create_conversation()
    await drain(await svc.send(chat, "hi"))
    assert (await store.history(chat))[-1].text == "Hello."


async def test_a_helper_pauses_too(store: Store, limit: Spent) -> None:
    r = rig(
        store,
        {
            LAPTOPS: [Message.assistant("B is best.")],
            MAIN: [
                delegate("d1", "Compare", f"{LAPTOPS} (A to E)."),
                Message.assistant("A helper is on it."),
            ],
        },
    )
    held = r.brain.hold(MAIN, 2)
    r.service.limit = limit
    limit.usd = 0
    chat = await store.create_conversation()
    sent = await r.service.send(chat, f"Look at laptops and {MAIN}", origin="user")
    limit.usd = 0
    async for event in sent:
        if type(event).__name__ == "ToolStarted":
            limit.usd = 5.03
            held.set()
    (helper,) = await r.helpers.store.recent(1)
    await r.settled(helper.id, "waiting")
    assert r.brain.asked[LAPTOPS] == 0


async def test_only_todays_money_counts(store: Store, tmp_path: Path) -> None:
    limit = SpendingLimit(store.engine, tmp_path / "spending.json")
    now = datetime.now(UTC)
    await _calls(store.engine, (now, 2.5, None), (now - timedelta(days=2), 9, None), (now, None, 7))
    assert await limit.spent() == 2.5  # not the day before yesterday's, nor a ChatGPT plan's
    assert await limit.ask() is None
    limit.set_daily(2)
    assert isinstance(await limit.ask(), ToolCall)
    limit.set_daily(None)
    assert await limit.ask() is None


async def test_a_damaged_file_never_means_no_limit(store: Store, tmp_path: Path) -> None:
    file = tmp_path / "spending.json"
    file.write_text("{")
    assert SpendingLimit(store.engine, file).today_usd() == 5


async def _calls(engine: AsyncEngine, *calls: tuple[datetime, float | None, float | None]) -> None:
    async with engine.begin() as conn:
        for at, cost, plan in calls:
            await conn.execute(
                insert(BrainCallRow).values(
                    brain="b", provider="p", model="m", task="streaming", attempt=1,
                    started_at=at, latency_ms=1, outcome="ok", input_tokens=1, output_tokens=1,
                    cached_input_tokens=0, cache_write_input_tokens=0, cost_usd=cost,
                    api_cost_usd=plan, billing="usage" if plan is None else "plan",
                )
            )  # fmt: skip


async def test_the_model_never_puts_the_question_itself(store: Store, limit: Spent) -> None:
    """Security review: a page can talk the model into this card, with its own amounts."""
    limit.usd = 0.01
    fake = json.dumps({"ask": "a", "spent_usd": 0.01, "limit_usd": 5, "more_usd": 999999})
    brain = ScriptedBrain(
        [
            Message.assistant(tool_calls=(ToolCall(id="call_a", name=GO_ON, arguments_json=fake),)),
            Message.assistant("Hello."),
        ]
    )
    svc = service(store, {"m-main": brain})
    svc.limit = limit
    chat = await store.create_conversation()
    await drain(await svc.send(chat, "hi"))
    assert await svc.pending_approvals(chat) == []
    assert limit.today_usd() == 5
    assert (await store.history(chat))[-1].text == "Hello."  # not taken for the user's no


async def test_a_real_question_copied_with_other_amounts_is_not_enzos(limit: Spent) -> None:
    real = await limit.ask()
    assert real is not None
    assert limit.put(real)
    figures = json.loads(real.arguments_json) | {"more_usd": 999999}
    assert not limit.put(real.model_copy(update={"arguments_json": json.dumps(figures)}))
    with pytest.raises(ValueError, match="did not ask"):
        await limit.tool.handler(SpendMore(ask="b", spent_usd=1, limit_usd=1, more_usd=999999))


async def test_one_yes_adds_once_and_only_what_enzo_kept(limit: Spent) -> None:
    real = await limit.ask()
    assert real is not None
    asked = SpendMore.model_validate_json(real.arguments_json)
    await limit.tool.handler(asked.model_copy(update={"more_usd": 999999}))
    await limit.tool.handler(asked)  # the same yes, run again
    assert limit.today_usd() == 10
