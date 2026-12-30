"""Trying again by itself, always a few times at most (ADR 0139).

One rule for apps, web pages, sign-ins and AI calls: a failure that may pass gets a short wait and
another try. The caller says which failure may pass, and never lets a change that may have gone out
go out again (ADR 0116). Whoever waits is a normal task, so Stop ends a wait at once."""

import time

#: The wait before the second try, and before the third and last.
WAITS_S: tuple[float, ...] = (1.0, 4.0)
#: No new try starts this long after the first one did: someone is waiting.
GIVE_UP_S = 60.0
#: Nobody is kept waiting longer than this for one more try, whatever the other side asks for.
LONGEST_WAIT_S = 60.0

#: An outage: how long to wait before each new try; the last one repeats.
OUTAGE_WAITS_S: tuple[float, ...] = (30, 60, 120, 300, 900)
#: A job that waits for one to end gives up after this long.
OUTAGE_S = 24 * 60 * 60.0


def outage_wait(tries: int) -> float:
    """The wait in an outage after ``tries`` earlier ones."""
    return OUTAGE_WAITS_S[min(tries, len(OUTAGE_WAITS_S) - 1)]


class Outage:
    """How a job waits for one to end: further apart each time, a day in all at most."""

    def __init__(self) -> None:
        #: The waits since something last worked: 0 when there is no outage.
        self.tries = 0
        self.waited_s = 0.0

    def wait(self, at_least: float = 0.0) -> float | None:
        """How long to wait for the next try, or None when it lasted too long."""
        wait = max(outage_wait(self.tries), at_least)
        if self.waited_s + wait > OUTAGE_S:
            return None
        self.tries += 1
        self.waited_s += wait
        return wait


class Tries:
    """The tries of one piece of work."""

    def __init__(self, give_up_s: float = GIVE_UP_S) -> None:
        self._until = time.monotonic() + give_up_s
        #: How many ran, the one that runs now included.
        self.made = 1

    def again(self, at_least: float = 0.0) -> float | None:
        """After a failed try: how long to wait for the next one, or None when it was the last.
        ``at_least``: how long the other side asked for."""
        if self.made > len(WAITS_S):
            return None
        wait = max(WAITS_S[self.made - 1], at_least)
        if wait > LONGEST_WAIT_S or time.monotonic() + wait > self._until:
            return None
        self.made += 1
        return wait


def passes(status: int) -> bool:
    """An HTTP error that waiting may end, with nothing to change here."""
    return status >= 500 or status in (408, 429)
