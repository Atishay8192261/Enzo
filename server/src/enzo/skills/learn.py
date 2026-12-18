"""Enzo learns playbooks from the user (decision 2026-12-03, ADR 0050).

Two notes ride with the user's message, for the brain only; nothing is saved here:

- **A repeated ask.** When this is at least the third time in ``WINDOW`` that the user asks for the
  same kind of thing (most of the words of the shorter ask are in the other, at least two), and no
  playbook covers it, and Enzo has not offered a playbook since the first of those asks: offer to
  save the steps as a playbook (``save_playbook``, a card with the exact file).
- **A correction.** When the reply before followed a playbook, a correction of how it went is a
  reason to offer a change to that playbook (the card shows the diff).

The comparison is by words, not meaning: it errs towards saying nothing (an unwanted suggestion
every few messages is worse than a missed one).
"""

import json
import re
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from enzo.agent.prompt import context_part
from enzo.brain.models import Message, ToolCall, ToolResult
from enzo.ideas import IdeaRefusedError, Ideas
from enzo.skills import RAN, Skill, playbook_run
from enzo.skills.user import Playbooks
from enzo.store.repository import Store
from enzo.tools.registry import ToolRegistry

#: How far back a repeated ask counts, and how many past asks are compared.
WINDOW = timedelta(days=60)
PAST_ASKS = 400
#: The third time is the charm: two earlier asks like this one.
REPEATS = 2
#: Share of the shorter ask's words that must be in the other.
OVERLAP = 0.6
_WORD = re.compile(r"[a-z][a-z']+")
_STOP_WORDS = """a an the and or but if then so to of in on at by for with from about into over
    under up
    down out off is are was were be been being am do does did done have has had can could will
    would shall should may might must i me my mine you your yours we us our it its this that these
    those there here what which who whom whose when where why how all any each every some no not
    please thanks thank just also too very really again now today tomorrow tonight like want need
    help let make get give tell show send me hi hey ok okay enzo"""
#: How the user wants the answer shaped, not what they ask for: "in one short line" is no ask.
_FORMAT_WORDS = """one two three short shorter brief briefly quick quickly line lines sentence
    sentences word words bullet bullets point points paragraph paragraphs"""
_STOP = frozenset(_STOP_WORDS.split()) | frozenset(_FORMAT_WORDS.split())


def words(text: str) -> frozenset[str]:
    """The content words of an ask, roughly stemmed (plural and -ing/-ed endings dropped)."""
    out = set()
    for found in _WORD.findall(text.lower()):
        if found in _STOP or len(found) < 3:
            continue
        stem = found
        for end in ("ing", "ed", "es", "s"):
            if found.endswith(end) and len(found) - len(end) >= 3:
                stem = found[: -len(end)]
                break
        out.add(stem)
    return frozenset(out)


def similar(a: frozenset[str], b: frozenset[str]) -> bool:
    shared = len(a & b)
    return shared >= 2 and shared >= OVERLAP * min(len(a), len(b))


def covered(ask: frozenset[str], skills: Sequence[Skill]) -> Skill | None:
    """A playbook whose title and "when" line are about this ask."""
    for s in skills:
        if similar(ask, words(f"{s.title} {s.when}")):
            return s
    return None


class Coach:
    """Notes that let the brain offer a playbook, or a change to one (never saves anything)."""

    def __init__(
        self,
        store: Store,
        playbooks: Playbooks,
        registry: ToolRegistry,
        ideas: Ideas | None = None,
    ) -> None:
        self.store = store
        self.playbooks = playbooks
        self.registry = registry
        #: Where a suggested playbook is kept until the user takes it or says no (ADR 0059).
        self.ideas = ideas

    async def note(
        self, text: str, history: Sequence[Message], origin: str, now: datetime | None = None
    ) -> str | None:
        """Before each new message: playbooks edited by hand count from now on; and, for the
        user's own message only, the notes above."""
        self.playbooks.refresh(self.registry)
        if origin != "user":
            return None
        # Running a playbook ("/weekly-review …") is never a reason to suggest one (ADR 0060).
        ran = playbook_run(text, self.playbooks.skills()) is not None
        repeated = None if ran else await self._repeated(text, now)
        notes = [n for n in (self._correction(history), repeated) if n]
        return "\n".join(notes) or None

    async def _repeated(self, text: str, now: datetime | None) -> str | None:
        ask = words(text)
        if len(ask) < 2:
            return None
        now = now or datetime.now(UTC)
        skills = self.playbooks.skills()
        past = [
            (at, said)
            for at, said in await self.store.user_asks(now - WINDOW, PAST_ASKS)
            # An earlier run already followed a playbook: it is not an ask to make one.
            if similar(ask, words(said)) and playbook_run(said, skills) is None
        ]
        if len(past) < REPEATS or covered(ask, skills) is not None:
            return None
        first = min(at for at, _ in past)
        if await self.store.asked_since("save_playbook", first):
            return None  # offered already for these asks: once is enough
        if self.ideas is not None:
            if any(similar(ask, words(a)) for a in await self.ideas.asks()):
                return None  # suggested already: waiting in Ideas, started or said no to
            # Each day once: three asks on one day read as that day, not the day three times.
            days = ", ".join(
                dict.fromkeys(f"{at:%a} {at.date().isoformat()}" for at, _ in sorted(past)[-3:])
            )
            try:
                await self.ideas.add(
                    f"Make a playbook for “{_clip(text, 60)}”",
                    "enzo",
                    why=f"You asked for this {len(past) + 1} times (before: {days}).",
                    ask=text,
                )
            except IdeaRefusedError:
                return None  # the ask holds what looks like a secret: no playbook offer for it
        earlier = "; ".join(
            f"“{_clip(said)}” on {at.date().isoformat()} ({at.strftime('%A')})"
            for at, said in sorted(past)[-3:]
        )
        return (
            f"The user has asked for this kind of thing {len(past) + 1} times now (earlier: "
            f"{earlier}). Do what they ask first. Then, in your reply, offer to save the steps "
            "as a playbook so it goes the same way every time (say when they usually ask, if "
            "the days show a routine; the offer also waits in their Ideas). If they want it, "
            "load the playbooks toolbox and call "
            "save_playbook with a short name and the whole file: 'title:' and 'when:' lines, a "
            "'---' line, '## Steps' (numbered), '## Check before saying it is done' and "
            "'## Present'. The user approves the exact file on a card; never save without it."
        )

    def _correction(self, history: Sequence[Message]) -> str | None:
        followed = last_playbook(history)
        if followed is None:
            return None
        return (
            f"Your last reply followed the playbook “{followed}”. If this message corrects how "
            "you did it (a step to add, skip or change, how to present it), do it their way, "
            "then offer to change that playbook: load the playbooks toolbox and call "
            f"save_playbook with name “{followed}” and the whole new file. The card shows the "
            "user the change; nothing changes without their yes."
        )


def last_playbook(history: Sequence[Message]) -> str | None:
    """The playbook the last turn followed: run from the apps (``/name``, marked in the message's
    context) or loaded with ``use_skill``; None if neither."""
    last_user = max((i for i, m in enumerate(history) if m.role == "user"), default=None)
    if last_user is None:
        return None
    context = context_part(history[last_user])  # never the user's own words
    if context is not None and (ran := RAN.search(context)) is not None:
        return ran.group(1)
    turn = history[last_user + 1 :]
    failed = {p.call_id for m in turn for p in m.parts if isinstance(p, ToolResult) and p.is_error}
    for m in turn:
        for part in m.parts:
            if isinstance(part, ToolCall) and part.name == "use_skill" and part.id not in failed:
                try:
                    args = json.loads(part.arguments_json)
                except ValueError:
                    continue
                name = args.get("name") if isinstance(args, dict) else None
                if isinstance(name, str):
                    return name
    return None


def _clip(text: str, n: int = 80) -> str:
    one = " ".join(text.split())
    return one if len(one) <= n else one[: n - 1] + "…"
