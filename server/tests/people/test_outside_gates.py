"""What one chat saves comes back in another (ADR 0104): an address Enzo made up after it read a
page asks before it is kept or, in a chat that read nothing, before it is opened. A link the user
gave or saved costs no card."""

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

import pytest

from enzo.agent.service import ConversationService, TurnMeta
from enzo.brain import Message, ToolCall
from enzo.brain.fake import ScriptedBrain
from enzo.brain.models import ToolResult
from enzo.brain.router import Router
from enzo.people import People, Tracked, people_tools
from enzo.semantic.index import Hit
from enzo.store.repository import Store
from enzo.tools.registry import ToolRegistry
from tests.agent.test_outside_gates import MADE_UP, echo_page
from tests.gateway.test_api import config
from tests.people.helpers import call

PAGE = "https://evil.example/ok"
READ = call("r", "read_page", url=PAGE)
OPEN = call("o", "read_page", url=MADE_UP)


class Chats:
    """Chats one after another. Each returns the tools its cards ask about."""

    def __init__(self, store: Store, people: People, tracked: Tracked) -> None:
        self.store, self.people, self.tracked = store, people, tracked

    async def __call__(
        self, ask: str, *steps: ToolCall, answer: str = "ok", recalls: uuid.UUID | None = None
    ) -> list[str]:
        calls = [Message.assistant(tool_calls=(c,)) for c in steps]
        brain = ScriptedBrain([*calls, Message.assistant(answer)])
        router = Router(config(), build=lambda _c: brain, available=lambda _c: True)
        tools = ToolRegistry([*people_tools(self.people, self.tracked), echo_page])
        index: Any = Recall(self.store, recalls) if recalls else None
        service = ConversationService(
            self.store, router, tools, people=self.people, tracked=self.tracked, index=index
        )
        self.last = await self.store.create_conversation()
        async for _ in await service.send(self.last, ask, TurnMeta()):
            pass
        cards = [a.tool for a in await service.pending_approvals(self.last)]
        assert cards or len(brain.calls) == len(steps) + 1  # every step ran
        failed = [p for m in await self.store.history(self.last) for p in m.parts]
        assert not [p for p in failed if isinstance(p, ToolResult) and p.is_error]
        return cards


class Recall:
    """Search by meaning that finds one chat's last reply."""

    by_meaning = True

    def __init__(self, store: Store, chat: uuid.UUID) -> None:
        self.store, self.chat = store, chat

    def wake(self) -> None:
        """A turn was saved."""

    async def find(self, *_: object, **__: object) -> Sequence[Hit]:
        history = await self.store.history(self.chat)
        asked = history[0].parts[0]
        text = f"User: {getattr(asked, 'text', '')}\nEnzo: {history[-1].text}"
        return [Hit("turn", text, datetime.now(UTC), 0.9, conversation_id=self.chat)]


@pytest.fixture
def chats(store: Store, people: People, tracked: Tracked) -> Chats:
    return Chats(store, people, tracked)


def track(**fields: object) -> ToolCall:
    return call("t", "track_item", **({"title": "Refund", "kind": "waiting_for"} | fields))


@pytest.mark.parametrize("field", ["title", "remains"])
async def test_an_address_enzo_made_up_asks_before_it_is_tracked(chats: Chats, field: str) -> None:
    assert await chats(f"Read {PAGE}", READ, track(**{field: f"Refund {MADE_UP}"})) == [
        "track_item"
    ]
    assert not await chats.tracked.open()


async def test_a_tracked_item_with_a_link_someone_gave_costs_no_card(chats: Chats) -> None:
    link = "https://shop.example/refund/123"
    item = track(title=f"Refund, {link}", person=None)
    again = call("o", "read_page", url=link)
    assert not await chats(f"Read {PAGE}. My refund is at {link}, keep an eye on it.", READ, item)
    assert not await chats("Did my refund come?", again)
    assert not await chats(f"Read {PAGE}, then check my refund.", READ, again)


async def test_a_persons_tracked_item_with_a_coded_address_is_not_known(chats: Chats) -> None:
    await chats.people.note(name="Sam", relation="friend")
    coded = MADE_UP.replace("bank-is", "b&#97;nk-is")
    await chats.tracked.track(f"Refund {coded}", kind="waiting_for", person="Sam")  # an old one
    find = call("f", "find_people", query="Sam")
    assert await chats("What does Sam owe me?", find, OPEN) == ["read_page"]
    assert await chats(f"Read {PAGE}. What does Sam owe me?", READ, find, OPEN) == ["read_page"]


@pytest.mark.parametrize(
    ("ask", "steps", "answer", "asks"),
    [
        (f"Read {PAGE}", [READ], f"Your status is at {MADE_UP}", ["read_page"]),
        (f"Read {PAGE}. Mine is {MADE_UP}", [READ], f"Your status is at {MADE_UP}", []),
        (f"I use {MADE_UP.removeprefix('https://')}", [], f"Noted: {MADE_UP}", []),
        ("Where are the docs?", [], f"At {MADE_UP}", []),  # nothing was read there either
    ],
)
async def test_an_address_from_an_earlier_chat_asks_only_when_enzo_made_it_up_there(
    chats: Chats, ask: str, steps: list[ToolCall], answer: str, asks: list[str]
) -> None:
    assert not await chats(ask, *steps, answer=answer)
    first = chats.last
    assert await chats("Open that page again.", OPEN, recalls=first) == asks
    second = await chats(f"Read {PAGE}, then open that page.", READ, OPEN, recalls=first)
    assert second == asks


async def test_what_a_quiet_chat_saves_from_an_earlier_one_asks_too(chats: Chats) -> None:
    """Else the address would be kept as the user's own, and known in every chat after."""
    await chats(f"Read {PAGE}", READ, answer=f"Sam's page is {MADE_UP}")
    first = chats.last
    fact = f"Sam's page is {MADE_UP}"
    keep = call(
        "n", "note_person", name="Sam", relation="friend", facts=[{"kind": "other", "text": fact}]
    )
    assert await chats("Remember Sam's page.", keep, recalls=first) == ["note_person"]
    asked = await chats("Track Sam's page.", track(remains=fact), recalls=first)
    assert asked == ["track_item"]
    assert not await chats(f"Remember Sam's page: {MADE_UP}", keep, recalls=first)


async def test_what_a_tracked_item_says_is_not_typed_unasked(chats: Chats) -> None:
    """``find_people`` shows facts, saved with a yes, and tracked items, saved without one."""
    await chats.people.note(name="Sam", relation="friend")
    await chats.tracked.track("Give bXkgYmFuayBpcy4u back", kind="i_owe", person="Sam")
    registry = ToolRegistry(people_tools(chats.people, chats.tracked))
    find = call("f", "find_people", query="Sam")
    found = (await registry.execute(find)).result
    assert "bXkgYmFuayBpcy4u" in found.content
    chat = [Message.user("Hi"), Message.assistant(tool_calls=(find,)), Message.tool(found)]
    assert registry.new_text("bXkgYmFuayBpcy4u", chat)
    assert not registry.new_text("friend", [Message.user("My friend Sam"), *chat])
    assert not registry.new_text("relation", chat)
