"""Prices Enzo did not read are listed under the reply (spec §14; ADR 0079)."""

import json
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from pydantic import BaseModel, ConfigDict

from enzo.agent import grounding
from enzo.agent.grounding import unchecked, unchecked_of_turn, unchecked_per_message, values
from enzo.agent.prompt import MemorySnippet, PastExcerpt, render_memory, render_past
from enzo.agent.service import ConversationService
from enzo.brain import Message, TextPart, ToolCall, ToolResult
from enzo.brain.fake import ScriptedBrain
from enzo.brain.router import Router
from enzo.store.repository import Store
from enzo.subagents import Helper
from enzo.subagents.manager import reports_note
from enzo.tools import ToolRegistry, tool
from enzo.tools.cards import card_tools
from enzo.tools.fence import fence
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


# ---------- Devin review on #159 ----------


def _search(query: str, hits: list[str]) -> list[Message]:
    call = ToolCall(id="s1", name="web_search", arguments_json=json.dumps({"query": query}))
    result = {"query": query, "hits": [{"title": "Shop", "snippet": h} for h in hits]}
    return [
        Message.assistant(tool_calls=(call,)),
        Message(
            role="tool",
            # Fenced as the registry stores outside content.
            parts=(
                ToolResult(
                    call_id="s1",
                    name="web_search",
                    content=fence(json.dumps(result), source="web_search"),
                ),
            ),
        ),
    ]


def test_a_search_query_echoed_back_is_not_something_enzo_read() -> None:
    guessed = _turn(*_search("copper kettle £59", []), Message.assistant("About £59."))
    assert unchecked_of_turn(guessed, lambda _n: True) == ["£59"]
    found = _turn(
        *_search("copper kettle £59", ["Copper kettle, now £59"]), Message.assistant("About £59.")
    )
    assert unchecked_of_turn(found, lambda _n: True) == []


def test_the_time_a_message_was_sent_is_not_a_source() -> None:
    sent = Message(
        role="user",
        parts=(
            TextPart(text="how much is a laptop?"),
            TextPart(text="[sent 2026-12-15T09:00:00+00:00; timezone: UTC; device: web]"),
        ),
    )
    assert unchecked_of_turn([sent, Message.assistant("About $2,026.")], lambda _n: True) == [
        "$2,026"
    ]
    said = Message.user("my budget is 2026 dollars")
    assert unchecked_of_turn([said, Message.assistant("So $2,026.")], lambda _n: True) == []


@pytest.mark.parametrize(
    ("reply", "sources", "left"),
    [
        ("It is €1 299.", ["Prix : 1 299 €"], []),
        ("It is €1 299.", ["Prix : 1\u00a0299 €"], []),
        ("It is €1 299.", [], ["€1 299"]),
        ("It is 1 299 €.", ["1299"], []),
        ("Only $299, for 3 299 people.", ["3 299 people"], ["$299"]),
        ("CHF 1'299", ["1'299.-"], []),
    ],
)
def test_amounts_grouped_with_spaces_read_as_one_number(
    reply: str, sources: list[str], left: list[str]
) -> None:
    assert unchecked([reply], sources) == left


def test_a_long_reopened_chat_reads_each_source_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each turn is checked against the chat so far, built up turn by turn, not re-read."""
    read: list[str] = []
    real = grounding._numbers

    def counting(text: str) -> set[Decimal]:
        read.append(text)
        return real(text)

    monkeypatch.setattr(grounding, "_numbers", counting)
    history: list[Message] = []
    for i in range(30):
        history += [Message.user(f"turn {i}"), Message.assistant(f"Costs £{i}.")]
    found = unchecked_per_message(history, lambda _n: True)
    assert len(read) == 30
    assert found == {}  # each "£i" is in its own turn's words ("turn i")


def test_enzos_own_words_from_past_chats_do_not_ground_a_price() -> None:
    """Recall brings excerpts of earlier chats, Enzo's replies among them: an old unchecked
    price must not vouch for itself (found as a flaky gateway test on a shared database)."""
    asked = Message(
        role="user",
        parts=(
            TextPart(text="kettles?"),
            TextPart(text="[sent 2026-12-15T09:00:00+00:00; timezone: UTC; device: web]"),
            TextPart(text=render_past([PastExcerpt("Enzo: a copper one is £59", "chat “K”")])),
            TextPart(
                text=render_memory(
                    [MemorySnippet("My budget is £80", "user", date(2026, 12, 1), 1)]
                )
            ),
        ),
    )
    turn = [asked, Message.assistant("Copper is £59, within your £80.")]
    assert unchecked_of_turn(turn, lambda _n: True) == ["£59"]


def test_a_price_read_in_an_earlier_turn_still_counts_when_the_chat_is_reopened() -> None:
    history = [
        Message.user("kettles?"),
        Message.assistant(
            tool_calls=(ToolCall(id="c1", name="read_shop", arguments_json='{"q": "k"}'),)
        ),
        _result("read_shop", "Steel kettle £29.99"),
        Message.assistant("Steel is £29.99."),
        Message.user("and the steel one again?"),
        Message.assistant("Still £29.99, and copper £64."),
    ]
    assert unchecked_per_message(history, lambda _n: True) == {5: ["£64"]}


def test_a_space_groups_only_three_digits() -> None:
    assert unchecked(["It is €1 2999."], ["2999"]) == ["€1"]


def test_a_helpers_report_is_not_something_enzo_read() -> None:
    """A helper's report is a model's words: repeating its guess is no check."""
    helper = Helper(
        id=7,
        parent_id=uuid.uuid4(),
        root_id=None,
        chat_id=uuid.uuid4(),
        coordinator_id=None,
        depth=1,
        title="Kettles",
        brief="b",
        request=None,
        status="done",
        report="A copper kettle costs about £59.",
        delivered_at=None,
        restarts=0,
        stopped_by=None,
        created_at=datetime.now(UTC),
        finished_at=None,
    )
    asked = Message(
        role="user",
        parts=(TextPart(text="and the copper one?"), TextPart(text=reports_note([helper]))),
    )
    assert unchecked_of_turn([asked, Message.assistant("About £59.")], lambda _n: True) == ["£59"]


@pytest.mark.parametrize(
    ("reply", "sources", "left"),
    [
        ("It costs $.99.", [], ["$.99"]),
        ("It costs $.99.", ["now 0.99"], []),
        ("The car costs $32k.", ["Price: $32,000"], []),
        ("The car costs $32k.", ["Only 32 left"], ["$32k"]),
        ("About 2 million dollars.", ["2,000,000"], []),
        ("About 2 million dollars.", [], ["2 million dollars"]),
        ("About $2 million.", ["2 left"], ["$2 million"]),
        ("About $2 million.", ["$2M"], []),
        # A capitalised scale is a scale too, in a claim and in a source (#165 review).
        ("Homes under $2 Million.", ["2 listings"], ["$2 Million"]),
        ("Homes under $2 Million.", ["$2,000,000"], []),
        ("About 2 Million dollars.", [], ["2 Million dollars"]),
        ("A $3BN deal.", ["3 bidders"], ["$3BN"]),
        ("A $3bn deal.", ["3BN"], []),
        ("Read $32\u212a here.", ["32"], []),  # the Kelvin sign is no thousand
        # Digits after a point with none before are a fraction, never a whole number.
        ("It costs $.999 per kWh.", ["999 reviews"], ["$.999"]),
        ("It costs $999.", [".999 per kWh"], ["$999"]),
        ("It costs $1.299.", ["1299 sold"], []),
        ("It costs $1.299.", ["1,299 sold"], []),
    ],
)
def test_short_and_scaled_amounts(reply: str, sources: list[str], left: list[str]) -> None:
    assert unchecked([reply], sources) == left


async def test_a_price_in_a_cards_other_text_is_checked_too() -> None:
    card = {
        "kind": "options",
        "title": "Hotels from €99",
        "items": [
            {
                "title": "Harbour Inn",
                "price": "€120",
                "detail": "Breakfast costs €25",
                "source": "https://hotel.example/€120",
            }
        ],
    }
    call = ToolCall(id="k1", name="show_card", arguments_json=json.dumps(card))
    shown = await ToolRegistry(card_tools()).execute(call)
    assert shown.status == "ok", shown.result.content
    turn = [
        Message.user("hotels?"),
        *_result_of("Harbour Inn, €120 a night"),
        Message.assistant(tool_calls=(call,)),
        Message(role="tool", parts=(shown.result,)),
        Message.assistant("Here it is."),
    ]
    outside = lambda name: name != "show_card"  # noqa: E731
    assert unchecked_of_turn(turn, outside) == ["€99", "€25"]


def _result_of(text: str) -> list[Message]:
    call = ToolCall(id="r9", name="read_shop", arguments_json='{"q": "h"}')
    return [
        Message.assistant(tool_calls=(call,)),
        Message(role="tool", parts=(ToolResult(call_id="r9", name="read_shop", content=text),)),
    ]
