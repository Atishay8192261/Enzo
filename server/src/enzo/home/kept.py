"""Home's last Google answers, kept a short while (the calendar and inbox widgets).

Home is read on every load. Asking Google each time spends its limits and makes Home wait, so
each answer is kept for ``FRESH_S``: within that, Home shows the kept copy; after it, Home still
shows the kept copy at once and one fresh read runs in the background. Only the first read, with
nothing kept yet, is waited for. One read per widget at a time, however many loads ask.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable, Hashable
from dataclasses import dataclass

#: How long a Google answer counts as fresh.
FRESH_S = 60.0


@dataclass(frozen=True)
class Kept[T]:
    at: float
    answer: T


class KeptAnswers[T]:
    def __init__(
        self, *, fresh_s: float = FRESH_S, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._fresh_s = fresh_s
        self._clock = clock
        self._kept: dict[Hashable, Kept[T]] = {}
        self._reads: dict[Hashable, asyncio.Task[T]] = {}

    async def get(self, key: Hashable, read: Callable[[], Awaitable[T]]) -> T:
        """The kept answer for ``key`` if fresh; a stale one at once, with a fresh read started;
        with nothing kept, the read itself. ``read`` turns its own errors into an answer."""
        kept = self._kept.get(key)
        if kept is not None and self._clock() - kept.at < self._fresh_s:
            return kept.answer
        task = self._reads.get(key)
        if task is None:
            task = asyncio.create_task(self._fill(key, read))
            self._reads[key] = task
            task.add_done_callback(lambda _t: self._reads.pop(key, None))
        if kept is not None:
            return kept.answer
        return await asyncio.shield(task)  # a load that goes away leaves the read running

    async def _fill(self, key: Hashable, read: Callable[[], Awaitable[T]]) -> T:
        answer = await read()
        self._kept[key] = Kept(self._clock(), answer)
        return answer

    def forget(self) -> None:
        """Drop every kept answer (Google was disconnected)."""
        self._kept.clear()
