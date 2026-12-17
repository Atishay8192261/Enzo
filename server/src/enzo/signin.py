"""Pick the request up after a sign-in (ADR 0088).

A turn that ends on "connect it first: /login google" (or GitHub) leaves the user's message
waiting. When that sign-in completes, the same message runs once more in the same chat. Nothing
here asks a model: the hint is the sign-in command inside the error of the turn's last tool call,
and the rest is a few comparisons. Approvals are untouched: the turn is an ordinary one.
"""

import logging
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from enzo.agent.loop import TurnOutcome
from enzo.agent.service import (
    ConversationNotFoundError,
    ConversationService,
    TurnInProgressError,
    TurnMeta,
)
from enzo.schedule.bus import Bus, Event

log = logging.getLogger("enzo.signin")

#: The sign-in a tool error asks for: ``/login google read``, ``run /login github``.
HINT = re.compile(r"/login (google|github)\b")
#: How long after the hint a sign-in still picks the request up.
RESUME_WINDOW = timedelta(minutes=30)
NOTE = (
    "The user asked this before and could not be helped because {name} was not connected. They "
    "have signed in now: do what they asked, using the tools as needed."
)
_NAMES = {"google": "Google", "github": "GitHub"}


@dataclass(frozen=True, slots=True)
class Pending:
    chat: uuid.UUID
    text: str
    provider: str
    at: datetime


def hint_of(outcome: TurnOutcome) -> str | None:
    """The provider a finished turn ended on a sign-in hint for: its last tool call failed with
    ``/login <provider>`` and it then answered. None for any other end."""
    if outcome.stop != "final_answer" or not outcome.tool_outcomes:
        return None
    last = outcome.tool_outcomes[-1]
    found = HINT.search(last.result.content) if last.status != "ok" else None
    return found.group(1) if found else None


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
        provider = hint_of(outcome) if origin == "user" and text.strip() else None
        if provider is not None:
            self._pending[chat] = Pending(chat, text, provider, self._clock())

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
        meta = TurnMeta(device="sign-in", note=NOTE.format(name=_NAMES[p.provider]))
        try:
            events = await self._service.send(
                p.chat, p.text, meta, origin="signin", background=True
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
