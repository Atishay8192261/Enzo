"""Prices Enzo did not read (spec §14 "Hallucinated price / date"; ADR 0079).

A reply's money amounts, in its words and on its cards, are checked in code against what Enzo
read from outside in this chat (results of tools whose output is outside content) and what the
user wrote. An amount found in neither is listed under the reply as not checked live: the brain
may have recalled it from training, and a price is acted on. The check is generous on purpose: an
amount counts as read if the same number appears anywhere in those sources, whatever its
currency or spelling (``1,299`` and ``1299.00`` are one number). It catches a price with no
source at all, not a misquoted one. Dates are left out (ADR 0079 #2).
"""

import json
import re
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from decimal import Decimal, InvalidOperation

from enzo.agent.prompt import PAST_HEADING, REPORTS_HEADING
from enzo.brain.models import Message, TextPart, ToolResult
from enzo.tools.cards import cards_of
from enzo.tools.fence import unfence
from enzo.tools.registry import ToolRegistry
from enzo.tools.unstored import is_stub

#: Says whether a tool's output is outside content (``Tool.untrusted_output``): a page, a search,
#: an email, a file. Cards and memories echo the brain's own words, so they ground nothing.
Outside = Callable[[str], bool]

_SYMBOL = r"(?:US\$|A\$|C\$|NZ\$|HK\$|S\$|R\$|\$|£|€|¥|₹|₩|₽|₺|₪|₫|฿)"
_CODE = r"(?:USD|EUR|GBP|INR|JPY|CNY|CAD|AUD|CHF|SEK|NOK|DKK|NZD|SGD|HKD|MXN|BRL|ZAR|KRW|AED)"
_WORD = r"(?:dollars?|euros?|pounds?|rupees?|yen|bucks)"
#: An amount grouped in threes by spaces or apostrophes (``1 299``, ``1\u202f299,50``,
#: ``1'299``): one number, in a reply and in a source alike. A space groups only whole threes.
_GROUPED = r"\d{1,3}(?:[ \u00a0\u202f']\d{3}(?!\d))+(?:[.,]\d+)?"
#: An amount as written otherwise: digits with commas or points between them (``1,299.00``,
#: ``1.299,00``), never a separator at its end (the full stop after "£30.").
_AMOUNT = rf"(?:{_GROUPED}|\d(?:[\d,.]*\d)?|\.\d+)"
#: A scale after an amount (``$32k``, ``2 million``, ``$3BN``): part of the price, in a reply and
#: a source, in any case (ASCII only: the Kelvin sign is no thousand).
_SCALE = r"(?:\s?(?ai:thousand|million|billion)|(?ai:k|m|bn))\b"
_SCALES = {"thousand": 1000, "k": 1000, "million": 10**6, "m": 10**6, "billion": 10**9, "bn": 10**9}
PRICE = re.compile(
    rf"(?<![\w$£€¥₹])(?:{_SYMBOL}|{_CODE}\s?)\s?(?P<before>{_AMOUNT})(?P<scale_b>{_SCALE})?"
    rf"|(?<![\d.,])(?P<after>{_AMOUNT})(?P<scale_a>{_SCALE})?"
    rf"\s?(?:{_SYMBOL}|(?:{_CODE}|{_WORD})\b)"
)
#: A number in a source, as written: the same grammar as a price's amount.
NUMBER = re.compile(rf"(?P<amount>{_AMOUNT})(?P<scale>{_SCALE})?")
#: The line a message was sent with (``[sent …; timezone: …]``): the clock, not a source.
_SENT = re.compile(r"^\[sent [^\]]*\]")


def unchecked_of_turn(messages: Sequence[Message], outside: Outside) -> list[str]:
    """The prices the last turn's reply gave (from its user message on) that nothing Enzo read
    or the user wrote in the chat so far holds, as the reply wrote them, in order."""
    start = max((i for i, m in enumerate(messages) if m.role == "user"), default=0)
    return _flag(_claims(messages[start:]), _known(_sources(messages, outside)))


def unchecked_per_message(history: Sequence[Message], outside: Outside) -> dict[int, list[str]]:
    """For a stored chat: each turn's unchecked prices, on the reply they go with (keyed like
    its files and cards: the turn's last assistant message with words). Each turn is checked
    against the chat up to its end, never against what came after it; what was read is built
    up turn by turn, so every source is read once however long the chat."""
    out: dict[int, list[str]] = {}
    known: set[Decimal] = set()
    calls = _arguments(history)
    starts = [i for i, m in enumerate(history) if m.role == "user"]
    for begin, end in zip([0, *starts], [*starts, len(history)], strict=True):
        turn = history[begin:end]
        known |= _known(_sources(turn, outside, calls))
        if any(isinstance(p, ToolResult) and is_stub(p) for m in turn for p in m.parts):
            continue  # what it read was never kept (ADR 0080): checked when the reply came only
        found = _flag(_claims(turn), known)
        replies = [begin + i for i, m in enumerate(turn) if m.role == "assistant"]
        texts = [i for i in replies if any(p.type == "text" for p in history[i].parts)]
        carriers = texts or replies
        if found and carriers:
            out[carriers[-1]] = found
    return out


def unchecked(claims: Iterable[str], sources: Iterable[str]) -> list[str]:
    """The prices in ``claims`` whose number is in no source, as written, once each."""
    return _flag(claims, _known(sources))


def _known(sources: Iterable[str]) -> set[Decimal]:
    known: set[Decimal] = set()
    for text in sources:
        known |= _numbers(text)
    return known


def _numbers(text: str) -> set[Decimal]:
    """Every number one source text holds, each in every way it could be meant."""
    out: set[Decimal] = set()
    for m in NUMBER.finditer(text):
        found = values(m.group("amount"))
        out |= found | scaled(found, m.group("scale"))  # "32k": 32 and 32,000
    return out


def _flag(claims: Iterable[str], known: set[Decimal]) -> list[str]:
    found: dict[str, None] = {}
    for text in claims:
        for m in PRICE.finditer(text):
            amount = values(m.group("before") or m.group("after"))
            scale = m.group("scale_b") or m.group("scale_a")
            if not (scaled(amount, scale) if scale else amount) & known:
                found[" ".join(m.group(0).split())] = None
    return list(found)


def scaled(amounts: set[Decimal], scale: str | None) -> set[Decimal]:
    """``amounts`` times a scale word or letter (``k`` is a thousand); nothing without one."""
    if not scale:
        return set()
    by = _SCALES[scale.strip().lower()]
    return {a * by for a in amounts}


def values(amount: str) -> set[Decimal]:
    """What a written amount can mean: ``1,299`` is 1299 (or 1.299 where a comma is the
    decimal mark), ``1.299,50`` is 1299.5, ``12,50`` is 12.5."""
    digits = re.sub(r"['\u00a0\u202f ]", "", amount)
    marks = [c for c in digits if c in ",."]
    if not marks:
        readings = [digits]
    elif len(set(marks)) == 2:  # both: the last one is the decimal mark
        point = digits[max(digits.rfind(","), digits.rfind("."))]
        whole, _, cents = digits.rpartition(point)
        readings = [re.sub(r"[,.]", "", whole) + "." + cents]
    elif len(marks) > 1:  # one mark, several times: it groups thousands
        readings = [re.sub(r"[,.]", "", digits)]
    else:
        whole, _, tail = digits.partition(marks[0])
        grouped = whole + tail
        # Three digits after the mark may group thousands, but only after digits: ".999" is
        # a fraction, never 999.
        readings = [grouped, f"{whole}.{tail}"] if len(tail) == 3 and whole else [f"{whole}.{tail}"]
    out: set[Decimal] = set()
    for r in readings:
        try:
            out.add(Decimal(r))
        except InvalidOperation:
            continue
    return out


def _claims(turn: Sequence[Message]) -> list[str]:
    claims = [
        p.text for m in turn if m.role == "assistant" for p in m.parts if isinstance(p, TextPart)
    ]
    for card in cards_of(turn):  # everything a card shows in words, never its links
        claims.append(card.title)
        for item in card.items:
            shown = (item.title, item.detail, item.when, item.where, item.price, item.note)
            claims += [text for text in shown if text]
    return claims


def _sources(
    messages: Sequence[Message], outside: Outside, calls: Mapping[str, set[str]] | None = None
) -> list[str]:
    """The user's words, with what rides in their message (memories, notes), but never the time
    it was sent nor excerpts of past chats, which hold Enzo's own earlier replies; and outside
    content Enzo read. A JSON result is read by its values, without the call's own arguments
    echoed back in it (a search result repeats its query: the brain's words, not something it
    read)."""
    asked = _arguments(messages) if calls is None else calls
    texts: list[str] = []
    for m in messages:
        for i, p in enumerate(m.parts):
            if m.role == "user" and isinstance(p, TextPart):
                if not (i and p.text.startswith((PAST_HEADING, REPORTS_HEADING))):
                    texts.append(_SENT.sub("", p.text) if i else p.text)
            elif isinstance(p, ToolResult) and outside(p.name):
                echoed = asked.get(p.call_id, set())
                texts += [v for v in _values(p.content) if v not in echoed]
    return texts


def _values(content: str) -> list[str]:
    """A result's text, out of its fence: the values of a JSON result (so ``\\u00a3`` reads as
    £), else as is (a shortened result, with its pointer)."""
    inside, _ = unfence(content)
    try:
        parsed = json.loads(inside)
    except ValueError:
        return [inside]
    return list(_leaves(parsed))


def _arguments(messages: Sequence[Message]) -> dict[str, set[str]]:
    """Each call's argument values, by call id."""
    out: dict[str, set[str]] = {}
    for m in messages:
        for call in m.tool_calls if m.role == "assistant" else ():
            try:
                out[call.id] = set(_leaves(json.loads(call.arguments_json)))
            except ValueError:
                continue
    return out


def _leaves(value: object) -> Iterator[str]:
    if isinstance(value, dict):
        for v in value.values():
            yield from _leaves(v)
    elif isinstance(value, list):
        for v in value:
            yield from _leaves(v)
    elif value is not None and not isinstance(value, bool):
        yield str(value)


def outside_of(registry: ToolRegistry) -> Outside:
    """Outside content per the tools as they are now; a tool no longer there (a removed
    connector) counts as outside, so a reopened chat never flags what it once read."""

    def outside(name: str) -> bool:
        t = registry.get(name)
        return t is None or t.untrusted_output

    return outside
