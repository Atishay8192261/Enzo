"""Pick the request up after a sign-in (ADR 0088).

A turn that ends on "connect it first: /login google" (or GitHub) leaves the user's message
waiting. When that sign-in completes, the same message runs once more in the same chat. Nothing
here asks a model: the hint is the sign-in command inside the error of the turn's last tool call,
and the rest is a few comparisons. Approvals are untouched: the turn is an ordinary one. The
pictures the user attached go with the words again, by id; one gone since, or no brain that can see
now, and the words run alone.
"""

import json
import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from enzo.agent.loop import TurnOutcome
from enzo.agent.service import (
    ConversationNotFoundError,
    ConversationService,
    ImageNotFoundError,
    TurnInProgressError,
    TurnMeta,
)
from enzo.brain import Message, TextPart, ToolCall
from enzo.brain.router import CantSeeImagesError
from enzo.connect_words import NAMES, named
from enzo.schedule.bus import Bus, Event
from enzo.tools.fence import holds_fenced
from enzo.tools.registry import ToolOutcome, ToolRegistry

log = logging.getLogger("enzo.signin")

#: How long after the hint a sign-in still picks the request up.
RESUME_WINDOW = timedelta(minutes=30)
NOTE = (
    "The user asked this before and could not be helped because {name} was not connected. They "
    "have signed in now: do what they asked, using the tools as needed."
)
#: Added to the note when the pictures they attached could not go with the words again.
NO_PICTURES = (
    " The pictures they attached then are no longer available: say so if the request needs them."
)


@dataclass(frozen=True, slots=True)
class Pending:
    chat: uuid.UUID
    text: str
    provider: str
    at: datetime
    #: The kept images the user attached to the message, by id.
    images: tuple[str, ...] = ()


def _said(outcome: TurnOutcome, registry: ToolRegistry) -> str | None:
    """The provider the final reply itself names, unless the chat read a page, a mail or a file:
    its words may be theirs (ADR 0104)."""
    if outcome.stop != "final_answer" or registry.read_outside_content(outcome.messages):
        return None
    return named(outcome.text)


def button_of(outcome: TurnOutcome, registry: ToolRegistry) -> str | None:
    """The account whose sign-in button goes under the reply. It runs nothing again, so any step
    that missed the account counts, not only the last, and the reply's own words after a tool."""
    if outcome.stop != "final_answer":
        return None
    missed = (_missed(o) for o in reversed(outcome.tool_outcomes))
    return next(filter(None, missed), None) or _said(outcome, registry)


def _missed(step: ToolOutcome) -> str | None:
    """The account a step failed for, in Enzo's own words: not in the outside's, and not in those
    of the call, which an error repeats and a page can have asked for."""
    error = step.result.content
    if step.status == "ok" or holds_fenced(error) or named(_all_text(step.call)):
        return None
    return named(error)


def _all_text(call: ToolCall) -> str:
    """All text in the call, as an error would repeat it."""
    try:
        parts = [call.name, json.loads(call.arguments_json)]
    except ValueError:
        return f"{call.name} {call.arguments_json}"
    said = []
    while parts:
        part = parts.pop()
        if isinstance(part, dict | list):
            parts += [*part, *part.values()] if isinstance(part, dict) else part
        else:
            said.append(str(part))
    return "\n".join(said)


def hint_of(outcome: TurnOutcome, registry: ToolRegistry) -> str | None:
    """The provider a finished turn ended on a sign-in hint for: its last tool call failed with
    ``/login <provider>`` and it then answered. A turn with no tool call at all may say so itself:
    the brain is told in its list of tools which account is missing. After a tool ran, words are
    no hint: what the user asked may be done already. Nor is an error in the outside's own words.
    None for any other end."""
    if outcome.stop != "final_answer":
        return None
    if not outcome.tool_outcomes:
        return _said(outcome, registry)
    return _missed(outcome.tool_outcomes[-1])


def images_of(outcome: TurnOutcome, text: str) -> tuple[str, ...]:
    """The images the user attached to the message a turn answered: the last user message with
    those words. Context notes ride after the words, so only the first part is compared."""
    for message in reversed(outcome.messages):
        if message.role == "user" and _words(message) == text:
            return tuple(dict.fromkeys(i.id for i in message.images))
    return ()


def _words(message: Message) -> str:
    first = message.parts[0]
    return first.text if isinstance(first, TextPart) else ""


class SignInResume:
    """Remembers, in memory, the chats whose last turn ended on a sign-in hint, and runs the
    message again when that sign-in completes. A restart forgets them (ADR 0088)."""

    def __init__(
        self,
        service: ConversationService,
        bus: Bus,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._service = service
        self._bus = bus
        self._clock = clock
        self._pending: dict[uuid.UUID, Pending] = {}
        service.add_hook(self)
        service.add_finished(self.record)

    def record(self, chat: uuid.UUID, text: str, origin: str | None, outcome: TurnOutcome) -> None:
        """A turn ended. Only the user's own turns wait for a sign-in: a resumed turn that fails
        again, or a scheduled run, never arms another."""
        if origin != "user":
            return
        images = images_of(outcome, text)
        named = hint_of(outcome, self._service.registry)
        provider = named if text.strip() or images else None
        if provider is not None:
            self._pending[chat] = Pending(chat, text, provider, self._clock(), images)

    async def moved_on(self, conversation_id: uuid.UUID) -> None:
        """Any newer message in the chat cancels what waited there."""
        self._pending.pop(conversation_id, None)

    async def turn_ended(self, conversation_id: uuid.UUID, stop: str | None) -> None:
        pass

    async def stop(self, conversation_id: uuid.UUID) -> bool:
        return False

    async def signed_in(self, provider: str) -> None:
        """``provider`` just connected: run the newest request that waited for it, if it is
        still fresh. Every request that waited for it is let go, so it runs once."""
        mine = [p for p in self._pending.values() if p.provider == provider]
        for p in mine:
            del self._pending[p.chat]
        now = self._clock()
        fresh = [p for p in mine if now - p.at <= RESUME_WINDOW]
        if fresh:
            await self._run(max(fresh, key=lambda p: p.at))

    async def _run(self, p: Pending) -> None:
        note = NOTE.format(name=NAMES[p.provider])
        try:
            try:
                events = await self._service.send(
                    p.chat,
                    p.text,
                    TurnMeta(device="sign-in", note=note),
                    origin="signin",
                    images=p.images,
                )
            except (ImageNotFoundError, CantSeeImagesError):
                # A picture deleted since, or no brain that can see now: the words go alone.
                log.info("signin.without_images", extra={"provider": p.provider})
                events = await self._service.send(
                    p.chat,
                    p.text,
                    TurnMeta(device="sign-in", note=note + NO_PICTURES),
                    origin="signin",
                )
        except (TurnInProgressError, ConversationNotFoundError):
            log.info("signin.not_resumed", extra={"provider": p.provider})
            return
        log.info("signin.resumed", extra={"provider": p.provider})
        async for _event in events:
            pass
        # Open apps read the chat again: the same event that shows a reviewed helper report.
        data = {"helper": None, "status": "reported", "conversation_id": str(p.chat)}
        self._bus.publish(Event("helper", data))
