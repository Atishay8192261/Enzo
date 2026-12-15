"""Prices Enzo did not read (spec §14 "Hallucinated price / date"; ADR 0079).

A reply's money amounts, in its words and on its cards, are checked in code against what Enzo
read from outside in this chat (results of tools whose output is outside content) and what the
user wrote. An amount found in neither is listed under the reply as not checked live: the brain
may have recalled it from training, and a price is acted on. The check is generous on purpose: an
amount counts as read if the same number appears anywhere in those sources, whatever its
currency or spelling (``1,299`` and ``1299.00`` are one number). It catches a price with no
source at all, not a misquoted one. Dates are left out (ADR 0079 #2).
"""

import re
from collections.abc import Callable, Iterable, Sequence
from decimal import Decimal, InvalidOperation

from enzo.brain.models import Message, TextPart, ToolResult
from enzo.tools.cards import cards_of
from enzo.tools.registry import ToolRegistry

#: Says whether a tool's output is outside content (``Tool.untrusted_output``): a page, a search,
#: an email, a file. Cards and memories echo the brain's own words, so they ground nothing.
Outside = Callable[[str], bool]

_SYMBOL = r"(?:US\$|A\$|C\$|NZ\$|HK\$|S\$|R\$|\$|£|€|¥|₹|₩|₽|₺|₪|₫|฿)"
_CODE = r"(?:USD|EUR|GBP|INR|JPY|CNY|CAD|AUD|CHF|SEK|NOK|DKK|NZD|SGD|HKD|MXN|BRL|ZAR|KRW|AED)"
_WORD = r"(?:dollars?|euros?|pounds?|rupees?|yen|bucks)"
#: An amount as written: digits with separators between them (``1,299.00``, ``1.299,00``,
#: ``1 299``), never a separator at its end (the full stop after "£30.").
_AMOUNT = r"\d(?:[\d,.'\u00a0\u202f]*\d)?"
PRICE = re.compile(
    rf"(?<![\w$£€¥₹])(?:{_SYMBOL}|{_CODE}\s?)\s?(?P<before>{_AMOUNT})"
    rf"|(?<![\d.,])(?P<after>{_AMOUNT})\s?(?:{_SYMBOL}|(?:{_CODE}|{_WORD})\b)"
)
#: A number in a source, as written.
NUMBER = re.compile(r"\d(?:[\d,.]*\d)?")


def unchecked_of_turn(messages: Sequence[Message], outside: Outside) -> list[str]:
    """The prices the last turn's reply gave (from its user message on) that nothing Enzo read
    or the user wrote in the chat so far holds, as the reply wrote them, in order."""
    start = max((i for i, m in enumerate(messages) if m.role == "user"), default=0)
    return _unchecked(messages[start:], _sources(messages, outside))


def unchecked_per_message(history: Sequence[Message], outside: Outside) -> dict[int, list[str]]:
    """For a stored chat: each turn's unchecked prices, on the reply they go with (keyed like
    its files and cards: the turn's last assistant message with words). Each turn is checked
    against the chat up to its end, never against what came after it."""
    out: dict[int, list[str]] = {}
    starts = [i for i, m in enumerate(history) if m.role == "user"]
    for begin, end in zip([0, *starts], [*starts, len(history)], strict=True):
        turn = history[begin:end]
        found = _unchecked(turn, _sources(history[:end], outside))
        replies = [begin + i for i, m in enumerate(turn) if m.role == "assistant"]
        texts = [i for i in replies if any(p.type == "text" for p in history[i].parts)]
        carriers = texts or replies
        if found and carriers:
            out[carriers[-1]] = found
    return out


def unchecked(claims: Iterable[str], sources: Iterable[str]) -> list[str]:
    """The prices in ``claims`` whose number is in no source, as written, once each."""
    known: set[Decimal] = set()
    for text in sources:
        for n in NUMBER.findall(text):
            known |= values(n)
    found: dict[str, None] = {}
    for text in claims:
        for m in PRICE.finditer(text):
            if not values(m.group("before") or m.group("after")) & known:
                found[" ".join(m.group(0).split())] = None
    return list(found)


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
        readings = [grouped, f"{whole}.{tail}"] if len(tail) == 3 else [f"{whole}.{tail}"]
    out: set[Decimal] = set()
    for r in readings:
        try:
            out.add(Decimal(r))
        except InvalidOperation:
            continue
    return out


def _unchecked(turn: Sequence[Message], sources: list[str]) -> list[str]:
    claims = [
        p.text for m in turn if m.role == "assistant" for p in m.parts if isinstance(p, TextPart)
    ]
    claims += [item.price for card in cards_of(turn) for item in card.items if item.price]
    return unchecked(claims, sources)


def _sources(messages: Sequence[Message], outside: Outside) -> list[str]:
    """The user's words (with what rides in their message: memories, notes) and outside
    content Enzo read."""
    texts: list[str] = []
    for m in messages:
        for p in m.parts:
            if m.role == "user" and isinstance(p, TextPart):
                texts.append(p.text)
            elif isinstance(p, ToolResult) and outside(p.name):
                texts.append(p.content)
    return texts


def outside_of(registry: ToolRegistry) -> Outside:
    """Outside content per the tools as they are now; a tool no longer there (a removed
    connector) counts as outside, so a reopened chat never flags what it once read."""

    def outside(name: str) -> bool:
        t = registry.get(name)
        return t is None or t.untrusted_output

    return outside
