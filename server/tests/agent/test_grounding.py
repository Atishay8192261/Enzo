"""Prices Enzo did not read are listed under the reply (spec §14; ADR 0079)."""

import json
from decimal import Decimal

import pytest
from pydantic import BaseModel, ConfigDict

from enzo.agent.grounding import unchecked, unchecked_of_turn, unchecked_per_message, values
from enzo.agent.service import ConversationService
from enzo.brain import Message, TextPart, ToolCall, ToolResult
from enzo.brain.fake import ScriptedBrain
from enzo.brain.router import Router
from enzo.store.repository import Store
from enzo.tools import ToolRegistry, tool
from enzo.tools.cards import card_tools
from tests.gateway.test_api import client, config, events, new_conversation


@pytest.mark.parametrize(
    ("reply", "sources", "left"),
    [
        ("Kettles start at £30.", ["Steel kettle, £30.00"], []),
        ("Kettles start at £30.", ["Steel kettle, £32"], ["£30"]),
        ("It costs $1,299.", ["Price: 1299.00 USD"], []),
        ("It costs 1.299,50 €.", ["Preis 1299,50"], []),
        ("About 12,50 € each.", ["12.50"], []),
        ("Flights from US$ 420 or 380 USD.", ["420"], ["380 USD"]),
        ("It's 45 dollars, or EUR 40.", ["45", "40"], []),
        ("No prices here, just 3 kettles in 2026.", [], []),
        ("£30 and again £30.", [], ["£30"]),
        ("The fee is $5.", ["Your budget is $500"], ["$5"]),
    ],
)
def test_a_price_counts_as_read_only_if_its_number_was(
    reply: str, sources: list[str], left: list[str]
) -> None:
    assert unchecked([reply], sources) == left


def test_an_amount_reads_every_way_it_could_be_meant() -> None:
    assert values("1,299") == {Decimal(1299), Decimal("1.299")}
    assert values("1.299,50") == {Decimal("1299.50")}
    assert values("1,299,000") == {Decimal(1299000)}
    assert values("12,5") == {Decimal("12.5")}
    assert values("1 299") == {Decimal(1299)}


class Query(BaseModel):
    model_config = ConfigDict(extra="forbid")
    q: str


class Page(BaseModel):
    text: str


@tool(name="read_shop", description="Read a shop page.", untrusted_output=True)
async def read_shop(args: Query) -> Page:
    return Page(text="Steel kettle £29.99. Glass kettle £35.")


def _turn(*messages: Message) -> list[Message]:
    return [Message.user("kettles?"), *messages]


def _result(name: str, content: str) -> Message:
    return Message(role="tool", parts=(ToolResult(call_id="c1", name=name, content=content),))


def test_only_outside_content_and_the_users_words_ground_a_price() -> None:
    """A tool that echoes the brain's own words (a card, a memory) grounds nothing."""
    turn = _turn(
        Message.assistant(tool_calls=(ToolCall(id="c1", name="remember", arguments_json="{}"),)),
        _result("remember", "Kettles cost £19"),
        Message.assistant("Kettles cost £19."),
    )
    assert unchecked_of_turn(turn, lambda name: name != "remember") == ["£19"]
    assert unchecked_of_turn(turn, lambda name: True) == []


def test_a_turn_is_checked_against_the_chat_so_far_never_what_came_after() -> None:
    history = [
        Message.user("kettles?"),
        Message.assistant("About £40."),
        Message.user("I saw one for £40 yesterday"),
        Message.assistant("Then £40 it is."),
    ]
    found = unchecked_per_message(history, lambda name: True)
    assert found == {1: ["£40"]}


async def test_unchecked_prices_go_with_the_reply_live_and_when_the_chat_is_reopened(
    store: Store,
) -> None:
    card = {
        "kind": "products",
        "title": "Kettles",
        "items": [
            {"title": "Steel", "price": "£29.99", "source": "https://shop.example/steel"},
            {"title": "Copper", "price": "£59", "source": "https://shop.example/copper"},
        ],
    }
    brain = ScriptedBrain(
        [
            Message.assistant(
                tool_calls=(ToolCall(id="r1", name="read_shop", arguments_json='{"q": "k"}'),)
            ),
            Message.assistant(
                tool_calls=(ToolCall(id="k1", name="show_card", arguments_json=json.dumps(card)),)
            ),
            Message.assistant("Steel is £29.99 and glass £35; a copper one is on the card."),
            Message.assistant("You're welcome."),
        ]
    )
    router = Router(config(), build=lambda _c: brain, available=lambda _c: True)
    svc = ConversationService(store, router, ToolRegistry([read_shop, *card_tools()]))
    async with client(svc) as c:
        cid = await new_conversation(c)
        r = await c.post(f"/conversations/{cid}/turns", json={"message": "kettles?"})
        done = events(r.text)[-1][1]
        assert done["unchecked"] == ["£59"]
        r = await c.post(f"/conversations/{cid}/turns", json={"message": "thanks"})
        assert events(r.text)[-1][1]["unchecked"] == []
        shown = (await c.get(f"/conversations/{cid}/messages")).json()
    carriers = [m for m in shown if "unchecked" in m]
    assert len(carriers) == 1
    assert carriers[0]["parts"][0] == {
        "type": "text",
        "text": "Steel is £29.99 and glass £35; a copper one is on the card.",
    }
    assert carriers[0]["unchecked"] == ["£59"]


def test_text_parts_only_from_the_reply() -> None:
    """The user's own words are never listed, even with a price nobody read."""
    turn = [Message(role="user", parts=(TextPart(text="is £12 fair?"),)), Message.assistant("Yes.")]
    assert unchecked_of_turn(turn, lambda name: True) == []
