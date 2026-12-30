"""What Enzo tracked is its own words, not the user's (ADR 0104)."""

import pytest

from enzo.agent.service import ConversationService, TurnMeta
from enzo.brain import Message
from enzo.brain.fake import ScriptedBrain
from enzo.brain.router import Router
from enzo.people import People, Tracked, people_tools
from enzo.store.repository import Store
from enzo.tools.registry import ToolRegistry
from tests.agent.test_outside_gates import MADE_UP, echo_page
from tests.gateway.test_api import config
from tests.people.helpers import call

OK = "https://evil.example/ok"


@pytest.mark.parametrize("field", ["title", "remains"])
async def test_what_enzo_tracked_is_not_the_users_word(
    store: Store, people: People, tracked: Tracked, field: str
) -> None:
    """A tracked item is saved with no card, then rides with the next message."""
    item = {"title": "Refund", "kind": "waiting_for"} | {field: f"Refund {MADE_UP}"}
    brain = ScriptedBrain(
        [
            Message.assistant(tool_calls=(call("r1", "read_page", url=OK),)),
            Message.assistant(tool_calls=(call("t1", "track_item", **item),)),
            Message.assistant("Done."),
            Message.assistant(tool_calls=(call("r2", "read_page", url=MADE_UP),)),
            Message.assistant("ok"),
        ]
    )
    router = Router(config(), build=lambda _c: brain, available=lambda _c: True)
    tools = ToolRegistry([*people_tools(people, tracked), echo_page])
    svc = ConversationService(store, router, tools, people=people, tracked=tracked)
    chat = await store.create_conversation()
    for text in (f"Read {OK}", "Thanks. What's next?"):
        assert not await svc.pending_approvals(chat)
        async for _ in await svc.send(chat, text, TurnMeta()):
            pass
    assert await svc.pending_approvals(chat)
