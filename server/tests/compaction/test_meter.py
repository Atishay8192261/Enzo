"""How full a chat is (EZ-12): the figure the apps show, from the same arithmetic as compaction."""

import json
import uuid
from pathlib import Path

import httpx2

from enzo.brain.models import Message
from enzo.brain.router import Router
from enzo.brain.tokens import estimate_tokens
from enzo.compaction import Budget
from enzo.config import Settings
from enzo.gateway.app import create_app
from enzo.store.repository import Store
from tests.compaction.fakes import config
from tests.compaction.test_long_chats import asked, say, service, words

SYSTEM = Message.system("You are Enzo.")


def bare(message: Message) -> Message:
    """A user message without the context, memory and notes that rode with it."""
    return (
        message.model_copy(update={"parts": message.parts[:1]})
        if message.role == "user"
        else message
    )


async def test_the_figure_is_the_prompt_estimate_against_the_compaction_budget(
    store: Store, tmp_path: Path
) -> None:
    cfg = config(compact_at=1_500, keep_recent=300)
    svc, fakes = service(store, tmp_path, cfg)
    chat = await store.create_conversation()
    await say(svc, chat, "Plan a trip to Lisbon.")
    await say(svc, chat, words(2))

    use = await svc.context(chat)
    assert use is not None
    history = await store.history(chat)
    tools = asked(fakes)[-1].tools  # what the next call offers (no toolbox loaded)
    whole = estimate_tokens([SYSTEM, *history], tools, chars_per_token=4.0)
    budget = Budget.of(cfg.brains["main"], cfg.context, reply=200)
    assert use.brain == "main"
    assert use.tokens == whole
    assert (use.compact_at, use.limit) == (budget.compact_at, budget.limit)
    assert use.percent == round(100 * whole / budget.compact_at)
    # The parts, each counted the same way, add up to it.
    assert use.instructions == estimate_tokens([SYSTEM], tools, chars_per_token=4.0)
    without = estimate_tokens([SYSTEM, *map(bare, history)], tools, chars_per_token=4.0)
    assert use.recalled == whole - without > 0  # each message's "[sent …]" context line
    assert use.summary == 0
    assert use.chat == whole - use.instructions - use.recalled


async def test_it_drops_after_older_turns_are_summarized(store: Store, tmp_path: Path) -> None:
    svc, _ = service(store, tmp_path, config(compact_at=1_500, keep_recent=300))
    chat = await store.create_conversation()
    seen = []
    n = 0
    while not await store.compactions(chat):
        n += 1
        await say(svc, chat, words(n))
        use = await svc.context(chat)
        assert use is not None
        seen.append(use)
    before, after = seen[-2], seen[-1]
    assert before.summary == 0
    assert after.summary > 0
    assert after.tokens < before.tokens
    assert after.percent < before.percent
    assert before.percent >= 75  # it was getting full: the meter showed it coming


async def test_done_and_the_endpoint_carry_it_and_say_null_when_nothing_is_connected(
    store: Store, tmp_path: Path
) -> None:
    svc, _ = service(store, tmp_path)
    chat = await store.create_conversation()
    app = create_app(Settings(env="test"), service=svc)
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://enzo") as c:
        turn = await c.post(f"/conversations/{chat}/turns", json={"message": "Hello there."})
        got = (await c.get(f"/conversations/{chat}/context")).json()
        missing = await c.get(f"/conversations/{uuid.uuid4()}/context")
        svc.router = Router(svc.router.config, available=lambda _: False)
        nothing = await c.get(f"/conversations/{chat}/context")
    done = next(
        json.loads(line.removeprefix("data: "))
        for block in turn.text.split("\n\n")
        if "event: done" in block
        for line in block.splitlines()
        if line.startswith("data: ")
    )
    assert done["context"] == got
    assert got["brain"] == "main"
    assert got["tokens"] == got["instructions"] + got["recalled"] + got["chat"] + got["summary"]
    assert 0 < got["percent"] < 100
    assert missing.status_code == 404
    assert nothing.status_code == 200
    assert nothing.json() is None
