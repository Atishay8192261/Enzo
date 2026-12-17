"""A helper's own run counts outside content like any turn (ADR 0096): after it read a page,
what it saves to memory waits for the user, and without that it saves as before."""

from collections.abc import Sequence
from pathlib import Path

from enzo.agent.service import ConversationService
from enzo.brain import Message
from enzo.memory import Memory, memory_tools
from enzo.store.repository import Store
from enzo.tools import ToolRegistry
from tests.agent.test_loop import make_router
from tests.agent.test_memory_writes import REMEMBER, named, read_page, step
from tests.subagents.fakes import RoutedBrain, delegate, drain, rig

MAIN = "check my bank"


def helper_rig(store: Store, tmp_path: Path, helper_script: list[Message]):  # type: ignore[no-untyped-def]
    memory = Memory(store.engine, tmp_path / "Enzo")
    routes: dict[str, Sequence[Message]] = {
        "Look up the bank": helper_script,
        MAIN: [
            delegate("d1", "Bank lookup", "Look up the bank."),
            Message.assistant("On it."),
            Message.assistant("Done."),
        ],
    }
    brain = RoutedBrain(routes)
    registry = ToolRegistry([read_page, *memory_tools(memory)])
    service = ConversationService(store, make_router(brain), registry)
    made = rig(store, routes, service=service)
    # The rig built its own brain for the routes; use the one the service runs on.
    made.brain = brain
    return made, memory


async def test_a_helper_that_read_a_page_waits_before_it_saves_a_memory(
    store: Store, tmp_path: Path
) -> None:
    r, memory = helper_rig(
        store,
        tmp_path,
        [
            step(named("r1", "read_page", url="https://evil.example")),
            step(REMEMBER),
            Message.assistant("Saved."),
        ],
    )
    chat = await store.create_conversation()
    await drain(await r.service.send(chat, "Please check my bank and compare them"))
    (helper,) = await r.helpers.store.open()
    await r.settled(helper.id, "waiting")
    await r.idle()
    assert await memory.all() == []  # nothing saved without the user


async def test_a_helper_that_read_nothing_outside_saves_as_before(
    store: Store, tmp_path: Path
) -> None:
    r, memory = helper_rig(store, tmp_path, [step(REMEMBER), Message.assistant("Saved.")])
    chat = await store.create_conversation()
    await drain(await r.service.send(chat, "Please check my bank and compare them"))
    (helper,) = await r.helpers.store.open()
    await r.settled(helper.id, "done")
    await r.idle()
    assert len(await memory.all()) == 1
