"""Cards: options, lists, agendas, products, an event, trips and links shown as cards, not raw text
(spec §10.3, ADR 0042).

``show_card`` is the dedicated creator: the brain gives the card's items as typed fields, and
the card goes with the reply it was made in, like a file (ADR 0038): the web app draws it as a
card (options can be picked), the terminal as a clean block. Its items are made printable here
(arguments come from the brain, and may carry a page's words: no escape codes reach a terminal),
and a source is an http(s) address only, shown as its site, like a citation.
"""

import json
from collections.abc import Sequence
from dataclasses import replace
from datetime import date
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from enzo.brain.models import Message, ToolResult
from enzo.tools.registry import Tool, plain_words, tool
from enzo.tools.web import page_name

SHOW_CARD = "show_card"
MAX_ITEMS = 12

type CardKind = Literal["options", "list", "agenda", "products", "event", "trips", "links"]

#: What each trip needs, in the order a reader looks for it.
TRIP_NEEDS = ("depart", "arrive", "origin", "destination")


class CardItemIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=160, description="The item, in a few words.")
    detail: str | None = Field(
        default=None, max_length=400, description="One or two short lines about it."
    )
    when: str | None = Field(
        default=None,
        max_length=80,
        description="For an agenda: its time in the user's words, like 'Tue 2 Dec, 09:00-10:30'.",
    )
    where: str | None = Field(default=None, max_length=160, description="A place, if any.")
    price: str | None = Field(
        default=None,
        max_length=40,
        description="For a product: its price with the currency, as the source shows it.",
    )
    source: str | None = Field(
        default=None,
        max_length=2000,
        description="The http(s) address it came from: shown as its site, like a citation.",
    )
    note: str | None = Field(
        default=None, max_length=60, description="A short tag: 'Best value', 'In stock'."
    )
    date: str | None = Field(
        default=None,
        max_length=10,
        description="For an event: its day as YYYY-MM-DD, drawn as a date tile.",
    )
    depart: str | None = Field(
        default=None, max_length=24, description="For a trip: when it leaves, like '07:27'."
    )
    arrive: str | None = Field(
        default=None, max_length=24, description="For a trip: when it gets in, like '12:37 +1'."
    )
    origin: str | None = Field(
        default=None, max_length=24, description="For a trip: where it leaves from, like 'JFK'."
    )
    destination: str | None = Field(
        default=None, max_length=24, description="For a trip: where it gets in, like 'CUN'."
    )
    duration: str | None = Field(
        default=None, max_length=24, description="For a trip: how long, like '6h 10m'."
    )
    stops: str | None = Field(
        default=None,
        max_length=40,
        description="For a trip: 'Nonstop', or the stops, like '1 stop, MIA'.",
    )


class CardParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: CardKind = Field(
        description=(
            "options: choices for the user to pick from; list: things to know or do; agenda: "
            "events or steps in time order (each with when); products: things to buy (each "
            "with price and source); event: one or a few calendar events (each with when, and "
            "date as YYYY-MM-DD); trips: flights or trains to pick from (each with depart, "
            "arrive, origin and destination, and duration, stops and price when known); links: "
            "pages worth opening (each with source, and detail saying what is there)."
        )
    )
    title: str = Field(min_length=1, max_length=160, description="What the card is about.")
    items: list[CardItemIn] = Field(min_length=1, max_length=MAX_ITEMS)


def _none(value: object) -> bool:
    return value is None


class CardItem(BaseModel):
    title: str
    detail: str | None = None
    when: str | None = None
    where: str | None = None
    price: str | None = None
    #: The source's address (http or https), and its site as people say it: ``argos.co.uk/kettles``.
    source: str | None = None
    site: str | None = None
    note: str | None = None
    # An event's day, and a trip's legs: left out when not given, so older cards read the same.
    date: str | None = Field(default=None, exclude_if=_none)
    depart: str | None = Field(default=None, exclude_if=_none)
    arrive: str | None = Field(default=None, exclude_if=_none)
    origin: str | None = Field(default=None, exclude_if=_none)
    destination: str | None = Field(default=None, exclude_if=_none)
    duration: str | None = Field(default=None, exclude_if=_none)
    stops: str | None = Field(default=None, exclude_if=_none)


class Card(BaseModel):
    kind: CardKind
    title: str
    items: list[CardItem]


class Shown(BaseModel):
    shown: bool
    card: Card
    #: Real AI took its own card for the approval card (ADR 0132 #9).
    note: str = (
        "This card only shows: nothing was done, and nobody was asked. To do something, call the "
        "tool that does it: Enzo asks the user by itself."
    )


class CardError(Exception):
    """A card that is missing what its kind needs, in plain words."""


def card_tools() -> list[Tool[Any, Any]]:
    @tool(
        name=SHOW_CARD,
        description=(
            "Show options, a list, an agenda, products, a calendar event, flights or trains, or "
            "links as a card in the chat, under your reply: use it whenever you present choices, "
            "products to buy, a schedule, an event, travel options, pages to open or a checklist, "
            "instead of writing them out. Keep your reply's text short: the card "
            "holds the items."
        ),
        activity=_showing,
        reads=True,
    )
    async def show_card(p: CardParams) -> Shown:
        return Shown(shown=True, card=make_card(p))

    # The card is read back from its result, so it is never shortened (ADR 0024).
    return [replace(show_card, keep_whole=True)]


def _showing(p: CardParams) -> str:
    return f"Showing {plain_words(p.title, 60)}"


def make_card(p: CardParams) -> Card:
    items: list[CardItem] = []
    for n, item in enumerate(p.items, start=1):
        if p.kind == "agenda" and not item.when:
            msg = f"item {n} of an agenda needs when"
            raise CardError(msg)
        if p.kind == "products" and not (item.price and item.source):
            msg = f"item {n} of a products card needs its price and source"
            raise CardError(msg)
        if p.kind == "event" and not item.when:
            msg = f"item {n} of an event card needs when"
            raise CardError(msg)
        if p.kind == "trips":
            missing = [k for k in TRIP_NEEDS if not getattr(item, k)]
            if missing:
                msg = f"item {n} of a trips card needs {', '.join(missing)}"
                raise CardError(msg)
        if p.kind == "links" and not item.source:
            msg = f"item {n} of a links card needs its source"
            raise CardError(msg)
        source = _web_address(item.source, n)
        items.append(
            CardItem(
                title=plain_words(item.title, 160),
                detail=_words(item.detail, 400),
                when=_words(item.when, 80),
                where=_words(item.where, 160),
                price=_words(item.price, 40),
                source=source,
                site=page_name(source) if source else None,
                note=_words(item.note, 60),
                date=_day(item.date, n),
                depart=_words(item.depart, 24),
                arrive=_words(item.arrive, 24),
                origin=_words(item.origin, 24),
                destination=_words(item.destination, 24),
                duration=_words(item.duration, 24),
                stops=_words(item.stops, 40),
            )
        )
    return Card(kind=p.kind, title=plain_words(p.title, 160), items=items)


def _words(text: str | None, limit: int) -> str | None:
    return (plain_words(text, limit) or None) if text else None


def _day(text: str | None, n: int) -> str | None:
    """A real calendar day as YYYY-MM-DD; anything else is refused, so a tile never lies."""
    if not text:
        return None
    try:
        return date.fromisoformat(text.strip()).isoformat()
    except ValueError:
        msg = f"item {n}'s date must be a day as YYYY-MM-DD"
        raise CardError(msg) from None


def _web_address(url: str | None, n: int) -> str | None:
    if not url:
        return None
    url = url.strip()
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        msg = f"item {n}'s source must be a web address (http or https)"
        raise CardError(msg)
    if any(not c.isprintable() or c.isspace() for c in url):
        msg = f"item {n}'s source has spaces or control characters"
        raise CardError(msg)
    return url


def cards_of(turn: Sequence[Message]) -> list[Card]:
    """The cards shown in these messages, in order (from the tool's own results)."""
    found: list[Card] = []
    for message in turn:
        for part in message.parts:
            if isinstance(part, ToolResult) and part.name == SHOW_CARD and not part.is_error:
                try:
                    found.append(Shown.model_validate(json.loads(part.content)).card)
                except (ValueError, ValidationError):
                    continue  # not a card this version reads: never break the chat
    return found
