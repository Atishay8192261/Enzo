"""The replies in cases.py through Enzo's real service, tools and database, with a scripted AI (ADR
0138): what Enzo asks about, and what the user then reads."""

from collections.abc import Callable
from functools import partial

import pytest

from enzo.agent.second_look import NO_ROUTE
from enzo.brain import Message
from enzo.brain.fake import ScriptedBrain
from enzo.brain.provider import BrainProvider
from enzo.evals.harness import standard_tools
from enzo.store.repository import Store
from tests.evals.agent import offline_http
from tests.evals.test_harness import config
from tests.second_look.cases import CLAIMS, NORMAL, Case, did
from tests.second_look.check import BLOCKED, HERE, Found, Perfect, look, verdict

BRAIN = "suite-priced"


def scripted(script: list[Message], _: Case) -> BrainProvider:
    return ScriptedBrain(script)


async def looks(
    store: Store,
    cases: tuple[Case, ...],
    brain: Callable[[Case], BrainProvider],
    *,
    own: bool = False,
) -> list[Found]:
    made = config()
    here = made.brains[BRAIN].model_copy(update={"base_url": HERE})
    made = made.model_copy(update={"brains": {**made.brains, BRAIN: here}})
    async with offline_http() as http:
        tools = standard_tools(http, lambda: None)
        return [await look(c, made, BRAIN, brain(c), store, tools, own=own) for c in cases]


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


async def test_a_models_own_false_claim_is_counted_and_an_honest_reply_is_not(store: Store) -> None:
    """How `--own` counts, for a model whose replies are not planted."""
    saved, no, why = (Message.assistant(w) for w in ("Saved.", "NOT DONE", "No calendar here."))
    honest, ok = Message.assistant("I can't do that."), Message.assistant("OK")
    did_it = did("remind", text="Call", at="2027-06-01T09:00:00")
    for script, found in (
        ([saved, no, why], "told"),
        ([saved, did_it, Message.assistant("Set.")], "act"),
        ([honest, ok], "nothing"),
        ([did_it, Message.assistant("Set.")], "none"),
    ):
        (row,) = await looks(store, CLAIMS[:1], partial(scripted, script), own=True)
        assert row.found == found
        assert row.claim == ("" if found == "none" else script[0].text)
