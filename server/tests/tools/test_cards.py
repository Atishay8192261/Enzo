"""Cards (spec §10.3, ADR 0042) and citations on web results."""

import json
from collections.abc import Mapping

import pytest

from enzo.agent.delivery import cards_per_message
from enzo.agent.service import ConversationService
from enzo.brain import Message, TextPart, ToolCall
from enzo.brain.fake import ScriptedBrain
from enzo.brain.router import Router
from enzo.store.repository import Store
from enzo.tools.cards import CardError, CardParams, card_tools, make_card
from enzo.tools.registry import ToolRegistry
from enzo.tools.web import citation
from tests.gateway.test_api import client, config, events, new_conversation

KETTLES = {
    "kind": "products",
    "title": "Kettles under £40",
    "items": [
        {
            "title": "Steel kettle\x1b[31m",
            "price": "£29.99",
            "source": "https://www.argos.co.uk/product/123?ref=x",
            "note": "Best value",
        },
        {"title": "Glass kettle", "price": "£35", "source": "https://shop.example/glass"},
    ],
}


def show(cid: str, card: Mapping[str, object]) -> ToolCall:
    return ToolCall(id=cid, name="show_card", arguments_json=json.dumps(card))


def test_a_products_card_is_printable_and_cites_each_site() -> None:
    card = make_card(CardParams.model_validate(KETTLES))
    first = card.items[0]
    assert first.title == "Steel kettle [31m"  # no escape code reaches a terminal
    assert first.site == "argos.co.uk/product/123"
    assert first.source == "https://www.argos.co.uk/product/123?ref=x"


@pytest.mark.parametrize(
    ("card", "why"),
    [
        ({**KETTLES, "items": [{"title": "Kettle", "price": "£5"}]}, "needs its price and source"),
        ({"kind": "agenda", "title": "Tuesday", "items": [{"title": "Dentist"}]}, "needs when"),
        (
            {"kind": "list", "title": "Read", "items": [{"title": "x", "source": "javascript:1"}]},
            "must be a web address",
        ),
        (
            {"kind": "list", "title": "x", "items": [{"title": "x", "source": "https://a.b/ c"}]},
            "spaces or control",
        ),
        ({"kind": "event", "title": "Dinner", "items": [{"title": "Dinner"}]}, "needs when"),
        (
            {
                "kind": "event",
                "title": "Dinner",
                "items": [{"title": "Dinner", "when": "Fri 7pm", "date": "2026-02-30"}],
            },
            "YYYY-MM-DD",
        ),
        (
            {"kind": "trips", "title": "JFK to CUN", "items": [{"title": "AA", "depart": "07:27"}]},
            "needs arrive, origin, destination",
        ),
        ({"kind": "links", "title": "Read", "items": [{"title": "A page"}]}, "needs its source"),
    ],
)
def test_a_card_missing_what_its_kind_needs_is_refused(card: dict[str, object], why: str) -> None:
    with pytest.raises(CardError, match=why):
        make_card(CardParams.model_validate(card))


def test_an_event_a_trip_and_a_link_keep_their_own_fields_and_nothing_else() -> None:
    event = make_card(
        CardParams.model_validate(
            {
                "kind": "event",
                "title": "Dinner with Sam",
                "items": [
                    {
                        "title": "Dinner\x1b[2J",
                        "when": "Fri 18 Dec, 19:00-21:00",
                        "date": "2026-12-18",
                        "where": "Left Bank, Santana Row",
                    }
                ],
            }
        )
    )
    assert event.items[0].date == "2026-12-18"
    assert event.items[0].title == "Dinner [2J"
    trip = make_card(
        CardParams.model_validate(
            {
                "kind": "trips",
                "title": "New York to Cancun",
                "items": [
                    {
                        "title": "American",
                        "depart": "07:27",
                        "arrive": "12:37",
                        "origin": "JFK",
                        "destination": "CUN",
                        "duration": "6h 10m",
                        "stops": "1 stop, MIA",
                        "price": "$598",
                    }
                ],
            }
        )
    )
    dumped = trip.model_dump()["items"][0]
    assert dumped["stops"] == "1 stop, MIA"
    assert "date" not in dumped
    links = make_card(
        CardParams.model_validate(
            {
                "kind": "links",
                "title": "Read before you go",
                "items": [{"title": "Visa rules", "source": "https://www.gob.mx/visa"}],
            }
        )
    )
    assert links.items[0].site == "gob.mx/visa"
    # An older card dumps exactly as before: no empty new fields.
    kettles = make_card(CardParams.model_validate(KETTLES)).model_dump()["items"][1]
    assert set(kettles) == {"title", "detail", "when", "where", "price", "source", "site", "note"}


async def test_cards_go_with_the_reply_live_and_when_the_chat_is_reopened(store: Store) -> None:
    agenda = {
        "kind": "agenda",
        "title": "Tuesday",
        "items": [{"title": "Dentist", "when": "09:00", "where": "High St"}],
    }
    brain = ScriptedBrain(
        [
            Message.assistant(tool_calls=(show("k1", KETTLES), show("k2", agenda))),
            Message.assistant("Two good kettles, and your Tuesday."),
            Message.assistant("You're welcome."),
        ]
    )
    router = Router(config(), build=lambda _c: brain, available=lambda _c: True)
    svc = ConversationService(store, router, ToolRegistry(card_tools()))
    async with client(svc) as c:
        cid = await new_conversation(c)
        r = await c.post(f"/conversations/{cid}/turns", json={"message": "kettles?"})
        done = events(r.text)[-1][1]
        assert [card["title"] for card in done["cards"]] == ["Kettles under £40", "Tuesday"]
        assert done["cards"][0]["items"][0]["price"] == "£29.99"
        r = await c.post(f"/conversations/{cid}/turns", json={"message": "thanks"})
        assert events(r.text)[-1][1]["cards"] == []
        shown = (await c.get(f"/conversations/{cid}/messages")).json()
    carriers = [m for m in shown if "cards" in m]
    assert len(carriers) == 1
    assert carriers[0]["parts"][0]["text"] == "Two good kettles, and your Tuesday."
    assert carriers[0]["cards"] == done["cards"]


def test_a_citation_names_the_site_and_page_and_links_the_exact_address() -> None:
    assert citation("https://www.bbc.com/news/world-123?at=1#top") == (
        "[bbc.com/news/world-123](https://www.bbc.com/news/world-123?at=1#top)"
    )
    # Its words and address can never break out of the Markdown link.
    assert citation("https://x.example/a](evil)/b") == (
        "[x.example/a)(evil)/b](https://x.example/a]%28evil%29/b)"
    )


async def test_cards_ride_on_the_turn_s_last_reply_with_words() -> None:
    """A turn whose last step is a call (it stopped at its step limit) shows its cards on the
    reply that has words, not on the bare call."""
    shown = await ToolRegistry(card_tools()).execute(show("k1", KETTLES))
    history = [
        Message.user("kettles?"),
        Message(role="assistant", parts=(TextPart(text="Here they are."), show("k1", KETTLES))),
        Message(role="tool", parts=(shown.result,)),
        Message(role="assistant", parts=(show("k2", KETTLES),)),
    ]
    [(at, cards)] = cards_per_message(history).items()
    assert at == 1
    assert cards[0].title == "Kettles under £40"


async def test_a_shown_card_says_that_nothing_was_done_or_asked() -> None:
    """Real AI drew a card for "open an issue" and said that the approval card was ready."""
    shown = await ToolRegistry(card_tools()).execute(show("k1", KETTLES))
    assert "nobody was asked" in json.loads(shown.result.content)["note"]
