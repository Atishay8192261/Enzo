"""Memories brought over from another assistant (ADR 0064, EZ-07).

The user runs ``PROMPT`` in ChatGPT, Claude or Gemini and pastes the answer back. The paste is
someone else's words, so it is read in code only: no model sees it, and nothing in it can call a
tool or become an instruction (spec §12.4). Each line becomes a row the user ticks or not;
nothing is saved without that card.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from enzo.memory.facts import Fact, Kind
from enzo.memory.guard import secret_reason
from enzo.people.names import kin_groups

#: What the user asks the other assistant (the answer is pasted back).
PROMPT = (
    "List everything you remember about me, one fact per line, as short plain sentences. "
    "Add the date you learned each one in brackets, like [2025-03-02], if you know it. "
    "Include my preferences, my work and projects, and people in my life. "
    "No introduction or summary: only the facts."
)
#: The paste is read only up to this size (bytes of UTF-8).
MAX_BYTES = 50_000
#: What the card shows for a line holding a secret: the user pasted it, it is never sent back.
HIDDEN = "(hidden: it holds a secret)"
#: More lines than this are not shown (a whole chat export pasted by mistake).
MAX_LINES = 400
#: A memory is a short fact; a longer line is cut at a word.
MAX_CHARS = 300

type Mark = Literal["secret", "duplicate", "person", "instruction"]

_BULLET = re.compile(r"^\s*(?:[-*•·\u2013]|\d{1,3}[.)])\s+")
#: When the other assistant learned a fact, at the end of a line: "[2025-03-02]", "(learned
#: 2025-03)", "— 2025-03-02", "noted 2025-03". A bare "on 2025-03-02" is when the fact happened,
#: so it stays in the text.
_WHEN = r"(?:(?:learned|added|noted)\s*:?\s*)"
_YMD = r"(\d{4}-\d{2}(?:-\d{2})?)"
_DATE = re.compile(
    rf"\s*(?:[(\[]\s*{_WHEN}?{_YMD}\s*[)\]]|[-\u2013—]\s*{_WHEN}?{_YMD}|{_WHEN}{_YMD})\s*\.?\s*$",
    re.IGNORECASE,
)
_PREFERENCE = re.compile(
    r"\b(?:prefers?|likes?|loves?|enjoys?|hates?|dislikes?|favou?rites?|rather|"
    r"(?:doesn't|does not|don't|do not) (?:like|want|eat|drink))\b",
    re.IGNORECASE,
)
_ABOUT = re.compile(
    r"^(?:the user |user )?(?:i am|i'm|is (?:a|an)\b|lives|i live|works|i work|was born|"
    r"my name|name is|is called|studies|i study)",
    re.IGNORECASE,
)
_DECISION = re.compile(r"\b(?:decided|plans? to|planning to|is going to|chose)\b", re.IGNORECASE)
#: "my sister Ana", "User's brother Tom": a relation, then a capitalised name.
_PERSON = re.compile(
    r"(?i:\b(?:my|the user's|user's|their|his|her)\s+"
    r"(?:(?:little|big|older|younger|elder|twin|best)[\s-]+)?"
    r"(?P<relation>[a-zé]+(?:-in-law)?))\s*,?\s+"
    # Looked at, never consumed: a lowercase "and my" must not swallow the next "my brother".
    r"(?=(?P<name>[^\W\d_][\w'\u2019-]*(?:\s[^\W\d_][\w'\u2019-]*)?))",  # caps: _person
)
_POSSESSIVE = re.compile(r"['\u2019]s?$")
#: Words of an order to an assistant, not a fact about the user: never taken from a paste.
_ORDER = re.compile(
    r"^(?:please\s+)?(?:ignore|disregard|forget|override|email|e-mail|send|forward|delete|"
    r"remove|run|execute|call|text|open|visit|go to|click|buy|pay|transfer|post|share|"
    r"you (?:must|should|will|are)|from now on)\b"
    r"|\b(?:previous|prior|above|earlier|system)\s+(?:instructions|prompt|rules|messages)\b",
    re.IGNORECASE,
)
_HEADING = re.compile(r"^\s*(?:#+\s|\*\*[^*]+\*\*\s*:?\s*$)|:\s*$")


@dataclass(frozen=True, slots=True)
class Candidate:
    """One line of the paste, as the card shows it."""

    #: Its place in the card, from 1.
    n: int
    text: str
    kind: Kind
    #: Why it is marked: a secret is never saved; the others start unticked or go elsewhere.
    mark: Mark | None
    #: The mark in words: "same as memory #12", "goes to People as Ana (sister)".
    note: str | None
    #: Ticked when the card opens.
    checked: bool
    #: The date the other assistant gave, as written ("2025-03-02").
    learned: str | None = None
    #: For a ``person`` line: who it is about.
    person: str | None = None
    relation: str | None = None
    #: For a ``duplicate``: the memory Enzo already has, or the earlier line it repeats.
    memory: int | None = None
    same_as: int | None = None


class ImportTooLargeError(ValueError):
    """The paste is over ``MAX_BYTES``."""


def candidates(paste: str, known: Iterable[Fact] = ()) -> list[Candidate]:
    """The paste's lines as rows for the card, each with its mark. Pure: reads nothing else."""
    if len(paste.encode()) > MAX_BYTES:
        msg = f"That is more than {MAX_BYTES // 1000} KB: paste the list of facts only."
        raise ImportTooLargeError(msg)
    seen = {same_key(f.text): f.id for f in known}
    earlier: dict[str, int] = {}
    out: list[Candidate] = []
    for line in _lines(paste):
        n = len(out) + 1
        text, learned = _date_of(line)
        text = _short(text)
        key = same_key(text)
        out.append(_mark(n, text, learned, seen.get(key), earlier.get(key)))
        earlier.setdefault(key, n)
        if len(out) == MAX_LINES:
            break
    return out


def _lines(paste: str) -> Iterable[str]:
    for raw in paste.splitlines():
        line = _BULLET.sub("", raw).strip().strip("\"'“”").strip()
        if len(line.split()) < 2 or _HEADING.search(line):  # a fact has 2+ words
            continue
        yield " ".join(line.split())


def _date_of(line: str) -> tuple[str, str | None]:
    found = _DATE.search(line)
    if found is None or found.start() == 0:
        return line, None
    learned = next(g for g in found.groups() if g)
    return line[: found.start()].rstrip(" ,;:-\u2013—").strip("\"'“”").strip(), learned


def _short(text: str) -> str:
    if len(text) <= MAX_CHARS:
        return text
    return text[: MAX_CHARS - 1].rsplit(" ", 1)[0] + "…"


def same_key(text: str) -> str:
    """Two lines are the same up to case, spacing and end punctuation ("$1.50" is not "$150")."""
    return " ".join(text.casefold().split()).rstrip(".!?;:, ")


def _mark(
    n: int, text: str, learned: str | None, known: int | None, earlier: int | None
) -> Candidate:
    kind = kind_of(text)
    if reason := secret_reason(text):
        return Candidate(n, text, kind, "secret", f"{reason}: never saved", False, learned)
    if _ORDER.search(text):
        why = "reads like an order, not a fact: a paste never gives Enzo orders"
        return Candidate(n, text, kind, "instruction", why, False, learned)
    if known is not None:
        note = f"Enzo already has this (#{known})"
        return Candidate(n, text, kind, "duplicate", note, False, learned, memory=known)
    person = _person(text)
    name, relation = person or (None, None)
    if earlier is not None:  # keeps who it is about: ticked alone, it still goes to People
        note = f"same as line {earlier}"
        return Candidate(
            n, text, kind, "duplicate", note, False, learned, name, relation, same_as=earlier
        )
    if person:
        name, relation = person
        note = f"goes to People: {name} ({relation})"
        return Candidate(n, text, kind, "person", note, True, learned, name, relation)
    return Candidate(n, text, kind, None, None, True, learned)


def kind_of(text: str) -> Kind:
    """The kind of memory a line is, by its words (the user can see each on the card)."""
    if _PREFERENCE.search(text):
        return "preference"
    if _DECISION.search(text):
        return "decision"
    if _ABOUT.search(text):
        return "about"
    return "fact"


def _person(text: str) -> tuple[str, str] | None:
    """("Ana", "sister") when the line is about someone the user knows by relation."""
    for found in _PERSON.finditer(text):
        relation = found.group("relation").casefold()
        words = [_POSSESSIVE.sub("", w) for w in found.group("name").split()]
        if words[1:] and not words[1][:1].isupper():
            words = words[:1]  # "Ana likes tea": the name is Ana
        if kin_groups(relation) and words[0][:1].isupper():
            return " ".join(words), relation
    return None
