"""The line for commands (ADR 0118): how many run at once, and who waits.

- As many commands as the computer has processors, from 2 to 8; two while memory is low.
- One command of a job (a turn) at a time: its next one waits for it.
- First come, first served, the user's own messages before background work.

Waiting is not running: it takes nothing from the command's own time limit, the chat says it, and
Stop leaves the line. The line is in memory only: after a restart nothing of it is left, and what
was cut off goes on, or not, by the queue's rules (ADR 0117), never by this one.
"""

import asyncio
import os
import secrets
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field

import psutil

from enzo.context import origin_var, turn_var

#: Below this much free memory no more than two commands run at once.
LOW_MEMORY = 1536 * 1024 * 1024
FEW = 2
#: How often a waiting command looks again: memory comes free without telling.
LOOK_S = 1.0

#: Says on the step's own line why it waits; None once it runs.
type Say = Callable[[str | None], None]


def places() -> int:
    return min(8, max(FEW, os.cpu_count() or FEW))


def memory_is_low() -> bool:
    return bool(psutil.virtual_memory().available < LOW_MEMORY)


@dataclass(eq=False)
class _Waiting:
    job: str
    person: bool
    ready: asyncio.Event = field(default_factory=asyncio.Event)


class Line:
    def __init__(self, places: int, *, low: Callable[[], bool] = memory_is_low) -> None:
        self.places = places
        self._low = low
        self._running: set[str] = set()
        self._waiting: list[_Waiting] = []

    @asynccontextmanager
    async def place(self, say: Say) -> AsyncIterator[None]:
        """Waits for a place, and holds it for as long as the command runs."""
        me = _Waiting(turn_var.get() or secrets.token_hex(4), origin_var.get() == "user")
        self._waiting.append(me)
        said: str | None = None
        try:
            self._admit()
            while not me.ready.is_set():
                if (words := self._why(me)) != said:
                    say(words)
                    said = words
                with suppress(TimeoutError):
                    async with asyncio.timeout(LOOK_S):
                        await me.ready.wait()
                self._admit()
            if said is not None:
                say(None)
            yield
        finally:
            if me.ready.is_set():
                self._running.discard(me.job)
            else:
                self._waiting.remove(me)
            self._admit()

    def _in_order(self) -> list[_Waiting]:
        return sorted(self._waiting, key=lambda w: not w.person)  # stable: else as they came

    def _admit(self) -> None:
        if not self._waiting:
            return
        free = min(self.places, FEW) if self._low() else self.places
        for waiting in self._in_order():
            if len(self._running) >= free:
                return
            if waiting.job not in self._running:
                self._waiting.remove(waiting)
                self._running.add(waiting.job)
                waiting.ready.set()

    def _why(self, me: _Waiting) -> str:
        if me.job in self._running:
            return "waits for the command before it"
        number = self._in_order().index(me) + 1
        if len(self._running) < self.places:
            return f"waits, this computer is low on memory: number {number} in line"
        return f"waits for a free place: number {number} in line"


#: Every command of this Enzo, whatever tool or chat it comes from.
COMMANDS = Line(places())
