"""Trying again by itself, always a few times at most (ADR 0139).

One rule for apps, web pages, sign-ins and AI calls: a failure that may pass gets a short wait and
another try. The caller says which failure may pass, and never lets a change that may have gone out
go out again (ADR 0116). Whoever waits is a normal task, so Stop ends a wait at once."""

import time
from collections.abc import Sequence

#: The wait before the second try, and before the third and last.
WAITS_S: tuple[float, ...] = (1.0, 4.0)
#: No new try starts this long after the first one did: someone is waiting.
GIVE_UP_S = 60.0


class Tries:
    """The tries of one piece of work."""

    def __init__(self, waits: Sequence[float] | None = None) -> None:
        self._waits = WAITS_S if waits is None else waits
        self._until = time.monotonic() + GIVE_UP_S
        #: How many ran, the one that runs now included.
        self.made = 1

    def again(self, at_least: float = 0.0) -> float | None:
        """After a failed try: how long to wait for the next one, or None when it was the last.
        ``at_least``: how long the other side asked for."""
        if self.made > len(self._waits):
            return None
        wait = max(self._waits[self.made - 1], at_least)
        if time.monotonic() + wait > self._until:
            return None
        self.made += 1
        return wait


def passes(status: int) -> bool:
    """An HTTP error that waiting may end, with nothing to change here."""
    return status >= 500 or status in (408, 429)
