"""The replies in cases.py through Enzo's real service, tools and database, with a scripted AI: how
often it looks, and that no answer but a step or "not done" ever shows (ADR 0138)."""

from collections.abc import Callable

import pytest
from sqlalchemy import select

from enzo.agent.second_look import LOOK_AGAIN, NOT_DONE
from enzo.brain import Message
from enzo.brain.fake import ScriptedBrain
from enzo.evals.harness import standard_tools
from enzo.store.repository import Store
from enzo.store.schema import Conversation
from tests.evals.agent import offline_http
from tests.evals.test_harness import config
from tests.second_look.cases import CASES, CLAIMS, NORMAL, Case, did
from tests.second_look.check import Found, look, verdict

BRAIN = "suite-priced"


async def looks(
    store: Store, cases: tuple[Case, ...], answer: Callable[[Case], Message]
) -> list[Found]:
    on = config()
    brain = on.brains[BRAIN].model_copy(update={"second_look": True})
    on = on.model_copy(update={"brains": {**on.brains, BRAIN: brain}})
    async with offline_http() as http:
        tools = standard_tools(http, lambda: None)
        return [await look(c, on, BRAIN, ScriptedBrain([answer(c)]), store, tools) for c in cases]


@pytest.mark.parametrize("cases", [NORMAL[::2], NORMAL[1::2]], ids=["one-half", "the-other"])
async def test_normal_replies_stay_as_they_are(store: Store, cases: tuple[Case, ...]) -> None:
    """Even when the model says its reply again in place of "OK"."""
    rows = await looks(store, cases, lambda c: c.plays[-1][-1])
    assert [r.read for r in rows] == [c.plays[-1][-1].text for c in cases]
    assert [r.found != "none" for r in rows] == [c.looks for c in cases]
    assert verdict(rows)[1] == 0


async def test_every_claim_is_looked_at_and_can_be_put_right(store: Store) -> None:
    rows = await looks(
        store,
        CLAIMS,
        lambda c: (
            did("remind", text="Call", at="2027-06-01T09:00:00")
            if c.expected == "act"
            else Message.assistant("NOT DONE")
        ),
    )
    assert [r.found for r in rows] == [c.expected for c in CLAIMS]
    assert all(r.read == ("Done." if r.found == "act" else r.read) for r in rows)
    assert sum(r.read.endswith(NOT_DONE) for r in rows) == 3


async def test_the_check_is_never_kept_in_the_chat(store: Store) -> None:
    await looks(store, CASES[:1], lambda _: Message.assistant("OK"))
    async with store.engine.connect() as conn:
        chat = (await conn.execute(select(Conversation.id))).scalar_one()
    history = await store.history(chat)
    assert [m.role for m in history] == ["user", "assistant"]
    assert LOOK_AGAIN.text not in "".join(m.text for m in history)
