"""What one memory is (spec §6.2, §6.5): a durable fact, who said it, when and where."""

import uuid
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal

type Kind = Literal["about", "preference", "person", "decision", "fact"]
type SaidBy = Literal["user", "inferred"]

KINDS: dict[Kind, str] = {
    "about": "About you",
    "preference": "Preferences",
    "person": "People",
    "decision": "Decisions",
    "fact": "Other facts",
}
#: When two memories about the same thing disagree (spec §14 "ask when conflict matters"): said
#: with recall and in the search tool, so a conflict found either way gets the same rule.
ASK_FIRST = (
    "If acting on the wrong one would matter (money, other people, something that cannot be "
    "undone), ask the user which holds first."
)
#: How one memory outranks another about the same thing (``Memory.outranked``), said the same way
#: with recall and in the search tool. Two guesses pair too: the winner is no confirmation.
OUTRANKS = (
    "The user's own word outranks a guess of Enzo's; between two of the same kind, the one "
    "learned later holds. A guess that outranks another is still only a guess."
)
#: Where a memory was learned when the user wrote it in Memory.md by hand, not in a chat run.
HAND_EDIT = "Memory.md"


@dataclass(frozen=True, slots=True)
class Fact:
    id: int
    text: str
    kind: Kind
    about: str | None
    said_by: SaidBy
    happened_on: date | None
    learned_at: datetime
    #: The chat it was learned in, by its title, when that chat still exists.
    chat: str | None
    conversation_id: uuid.UUID | None
    #: The user wrote or changed it in Memory.md by hand (spec §11.2).
    edited_by_hand: bool = False
    #: The assistant the user imported it from ("ChatGPT"), ADR 0064.
    imported_from: str | None = None
    #: Kept and found by search, never recalled unasked (ADR 0094).
    quiet: bool = False
    #: Why it comes with every message (ADR 0121, ``always.why_sent``); None: only when a message
    #: is about it.
    always: Literal["safety", "diet", "self", "manner"] | None = None


def same_key(text: str) -> str:
    """Two lines are the same up to case, spacing and end punctuation ("$1.50" is not "$150")."""
    return " ".join(text.casefold().split()).rstrip(".!?;:, ")


def provenance(fact: Fact) -> str:
    """Where a memory came from, in words: "you said, 20 Nov 2026, in “Trip to NYC”"."""
    if fact.edited_by_hand:
        who = "edited by hand in Memory.md"
    elif fact.imported_from:
        who = f"imported from {fact.imported_from}"
    else:
        who = "you said" if fact.said_by == "user" else "Enzo inferred"
    parts = [who, f"{fact.learned_at.astimezone():%-d %b %Y}"]
    if fact.happened_on:
        parts.append(f"happened {fact.happened_on:%-d %b %Y}")
    if fact.chat:
        parts.append(f"in “{fact.chat}”")
    return ", ".join(parts)


#: How the memories recalled for a message start, in the part that rides with it (ADR 0007).
#: Forgetting a memory finds its line under this heading in saved chats and takes it out.
MEMORY_HEADING = "Relevant memory from Enzo's records:"


def memory_line_start(memory_id: int) -> str:
    """How a recalled memory's line starts (``- #12 Prefers aisle seats …``)."""
    return f"- #{memory_id} "
