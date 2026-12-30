"""What is left of a turn that was cut off in the middle, by a crash or an error (ADR 0116).

A step that was about to run is on record before it runs (``Starting``), and its record goes with
the save of its result. So after a crash, a call found open is one of three things: it had started
(nobody knows whether it went through), it had not (it did not happen), or its card still waits.
Only a started one that just reads (``Tool.reads``) may simply be done again. Any other never runs
again on the same yes: the brain and the user are told it is not known, and doing it again is a
new call that waits for the user, also when the tool needed no yes the first time.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from enzo.agent.history import open_calls
from enzo.brain.models import Message, ToolCall
from enzo.tools.registry import FailureKind, ToolOutcome, ToolRegistry

#: The brain hears this for a step that changes something: it may have sent, saved or deleted.
UNKNOWN_ACTION = (
    "Enzo was cut off while this step ran, so it is not known whether it went through. Do not "
    "say it worked and do not say it failed. Do not do it again on your own: check whether it "
    "happened if you can, and tell the user."
)
#: And this for one that only reads.
LOST = "Enzo was cut off while this step ran, and its result was lost. Do it again if needed."
NOT_STARTED = "Not run: Enzo was cut off before this step started, so it did not happen."
YES_NOT_STARTED = (
    "Not run: the user said yes, but Enzo was cut off before this step started, so it did not "
    "happen. Ask again if it is still wanted."
)
DECLINED = "The user declined this action."


@dataclass(frozen=True, slots=True)
class Starting:
    """A call about to run: put on record first, so a crash can never run it twice (ADR 0116)."""

    call_id: str
    #: The step in plain words: what its card said, or what the chat shows while it runs.
    words: str
    #: The approval it runs on; None: it needs none.
    approval_id: str | None = None
    #: It only looks something up (``Tool.reads``): doing it again changes nothing.
    reads: bool = False


@dataclass(frozen=True, slots=True)
class Card:
    """The user's answer to an open call's card."""

    approved: bool | None
    words: str


@dataclass(frozen=True, slots=True)
class Unfinished:
    """What the store holds of a cut turn."""

    #: A turn was going (in this process or one that is gone).
    running: bool
    #: The reply's words that reached the user and are in no saved message.
    said: str
    #: The calls that were about to run, by call id.
    started: Mapping[str, Starting]


@dataclass(frozen=True, slots=True)
class Settled:
    """How the chat goes on: messages that keep its history whole, and what the user hears."""

    messages: tuple[Message, ...]
    outcomes: tuple[ToolOutcome, ...]
    #: Steps that change something and may or may not have happened, in plain words.
    unsure: tuple[str, ...]


def settle(
    history: Sequence[Message],
    left: Unfinished,
    cards: Mapping[str, Card],
    *,
    goes_on: bool,
) -> Settled:
    """Close what a cut turn left open. ``cards``: the answers, by call id. ``goes_on``: the
    turn is picked up again by itself (a helper's), so no words of Enzo's end it."""
    outcomes = [_outcome(c, left.started.get(c.id), cards.get(c.id)) for c in open_calls(history)]
    messages = [Message.tool(*(o.result for o in outcomes))] if outcomes else []
    unsure = tuple(s.words for s in left.started.values() if not s.reads)
    if not goes_on:
        missed = _missed(history, left, cards)
        messages.append(Message.assistant(_words(left, unsure, missed, worked=_worked(history))))
    return Settled(tuple(messages), tuple(outcomes), unsure)


def unsure_words(unsure: Sequence[str]) -> str:
    """What the user reads about actions nobody knows the end of."""
    what = " and ".join(f"“{w}”" for w in unsure)
    them = "it" if len(unsure) == 1 else "they"
    return (
        f"Enzo was cut off while it was doing this: {what}. There is no way to tell from here "
        f"whether {them} went through, so please check before asking for it again."
    )


def _outcome(call: ToolCall, started: Starting | None, card: Card | None) -> ToolOutcome:
    kind: FailureKind = "not_run"
    if started is not None:
        kind, why = ("stopped", LOST) if started.reads else ("unknown", UNKNOWN_ACTION)
    elif card is not None and card.approved is False:
        kind, why = "declined", DECLINED
    else:
        why = YES_NOT_STARTED if card is not None and card.approved else NOT_STARTED
    outcome = ToolRegistry.not_executed(call, kind, why)
    return replace(outcome, label=started.words) if started is not None else outcome


def _missed(history: Sequence[Message], left: Unfinished, cards: Mapping[str, Card]) -> list[str]:
    """Approved, and never started."""
    return [
        cards[c.id].words
        for c in open_calls(history)
        if c.id not in left.started and c.id in cards and cards[c.id].approved
    ]


def _worked(history: Sequence[Message]) -> bool:
    """Steps of the cut turn finished: sending the message again would do them twice."""
    last = max((i for i, m in enumerate(history) if m.role == "user"), default=-1)
    return any(m.role == "tool" for m in history[last + 1 :])


def _words(left: Unfinished, unsure: Sequence[str], missed: Sequence[str], *, worked: bool) -> str:
    said = left.said.strip()
    notes = [unsure_words(unsure)] if unsure else []
    if missed:
        what = " and ".join(f"“{w}”" for w in missed)
        notes.append(
            f"You said yes to {what}, but Enzo was cut off before it started, so it did not "
            "happen. Ask again if you still want it."
        )
    if not notes and worked:
        notes = [
            "Enzo was cut off before it finished this reply. The steps above are done: say “go "
            "on” instead of sending it again."
        ]
    if not notes:
        notes = [
            "Enzo was cut off before it finished this reply."
            if said
            else "Enzo was cut off before it answered this. Send it again if you still need it."
        ]
    return "\n\n".join([said, *notes] if said else notes)
