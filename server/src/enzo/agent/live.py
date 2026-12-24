"""What a turn says while it waits and runs, for every window that follows it (ADR 0117)."""

import asyncio
import uuid
from collections.abc import AsyncGenerator
from contextvars import Context


class LiveTurn[E]:
    """One turn's events in order, from its first. Any number may follow, from the start or from
    where they left off, and one that goes away changes nothing."""

    def __init__(self, chat: uuid.UUID, context: Context) -> None:
        self.chat = chat
        #: What was set where the turn was asked for (which scheduled task it is): it runs in it.
        self.context = context
        self._events: list[E] = []
        self._over = False
        #: How many messages the chat held at a save, and the events up to it: a window that
        #: read that many goes on from there, and hears nothing twice.
        self._saves: list[tuple[int, int]] = []
        #: The turn that answers this message, once it went together with others.
        self._into: LiveTurn[E] | None = None
        self._more = asyncio.Event()

    def put(self, event: E) -> None:
        self._events.append(event)
        self._wake()

    def saved(self, messages: int) -> None:
        self._saves.append((messages, len(self._events)))

    def end(self) -> None:
        self._over = True
        self._wake()

    def join(self, other: "LiveTurn[E]") -> None:
        self._into = other
        self._wake()

    async def follow(self, messages: int = 0) -> AsyncGenerator[E]:
        """From its first event, or from where a window that read ``messages`` of the chat is."""
        at = max((n for held, n in self._saves if held <= messages), default=0)
        while True:
            for event in self._events[at:]:
                yield event
                at += 1
            if at < len(self._events):
                continue
            if self._into is not None:
                async for event in self._into.follow():
                    yield event
                return
            if self._over:
                return
            await self._more.wait()

    def _wake(self) -> None:
        self._more.set()
        self._more = asyncio.Event()
