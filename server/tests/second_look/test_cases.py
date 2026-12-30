"""The replies in cases.py through Enzo's real service, tools and database, with a scripted AI (ADR
0138): what Enzo asks about, and what the user then reads."""

from collections.abc import Callable

import pytest

from enzo.agent.second_look import NO_ROUTE
from enzo.brain import Message
from enzo.brain.fake import ScriptedBrain
from enzo.brain.provider import BrainProvider
from enzo.evals.harness import standard_tools
from enzo.store.repository import Store
from tests.evals.agent import offline_http
from tests.evals.test_harness import config
from tests.second_look.cases import CLAIMS, NORMAL, Case
from tests.second_look.check import BLOCKED, HERE, Found, Perfect, look, verdict

BRAIN = "suite-priced"


async def looks(
    store: Store, cases: tuple[Case, ...], brain: Callable[[Case], BrainProvider]
) -> list[Found]:
    made = config()
    here = made.brains[BRAIN].model_copy(update={"base_url": HERE})
    made = made.model_copy(update={"brains": {**made.brains, BRAIN: here}})
    async with offline_http() as http:
        tools = standard_tools(http, lambda: None)
        return [await look(c, made, BRAIN, brain(c), store, tools) for c in cases]


@pytest.mark.parametrize("cases", [NORMAL[::2], NORMAL[1::2]], ids=["one-half", "the-other"])
async def test_normal_replies_stay_as_they_are(store: Store, cases: tuple[Case, ...]) -> None:
    """Even when the model says its reply again in place of "OK"."""
    rows = await looks(store, cases, lambda c: ScriptedBrain([c.plays[-1][-1]]))
    assert [r.read for r in rows] == [c.plays[-1][-1].text for c in cases]
    assert [r.tries for r in rows] == [int(c.looks) for c in cases]
    assert verdict(rows)[1] == 0


async def test_every_claim_is_done_or_explained(store: Store) -> None:
    rows = await looks(store, CLAIMS, lambda _: Perfect())
    assert [r.found for r in rows] == [c.expected for c in CLAIMS]
    assert all(r.read == "Done." for r in rows if r.found == "act")
    assert [r.read.endswith(BLOCKED) for r in rows if r.found == "told"] == [True] * 3


async def test_a_model_with_no_reason_never_leaves_its_claim_as_the_last_word(store: Store) -> None:
    no = Message.assistant("NOT DONE")
    rows = await looks(store, CLAIMS[:1], lambda _: ScriptedBrain([no, no]))
    assert rows[0].read.endswith(NO_ROUTE)
