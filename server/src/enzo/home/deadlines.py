"""Deadline cards (ADR 0102 #3): mail from the last week that usually carries a date to act on.

Fixed Gmail searches, read-only, through the same path the brief reads mail (``Reader``); no model
call, so an email can never steer anything. The sender and subject are outside words, shown the
way the brief shows them. Nothing is sent, changed, labelled or archived. Without Gmail there are
no cards (the connection card says why); a read error is a log line and no cards.
"""

import asyncio
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Any

from enzo.brief.compose import Reader, _sender, shown
from enzo.hooks.sources import PollError, listed

log = logging.getLogger("enzo.home")

#: Excluded from every search.
_QUIET = "newer_than:7d -category:promotions -category:social"
#: kind: the Gmail search for it. Fixed words, in this order of kinds.
SEARCHES = {
    "bill": (
        '(subject:(invoice OR bill OR "payment due" OR "amount due" OR "due date") '
        f'OR "payment is due") {_QUIET}'
    ),
    "renewal": (
        '(subject:(renewal OR renew OR subscription OR expires OR expiring OR "trial ends") '
        f'OR "will renew") {_QUIET}'
    ),
    "travel": (
        f"subject:(flight OR train OR hotel OR booking OR reservation OR itinerary OR boarding) "
        f"{_QUIET}"
    ),
    "invite": f'subject:(rsvp OR invitation OR invited OR "please reply" OR "reply by") {_QUIET}',
    "delivery": (
        f'subject:(shipped OR "out for delivery" OR arriving OR delivered OR tracking) {_QUIET}'
    ),
}
MAX_CARDS = 5
#: How long a list is kept before it is read again.
KEEP_FOR = timedelta(hours=3)
_THREAD_ID = re.compile(r"[A-Za-z0-9]{1,64}")


@dataclass(frozen=True, slots=True)
class Deadline:
    #: The dismissal key: one card per thread.
    key: str
    kind: str
    sender: str
    subject: str
    at: datetime | None
    gmail_url: str


def _date(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        when = datetime.fromisoformat(value)
    except ValueError:
        try:
            when = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return None
    return when if when.tzinfo is not None else when.replace(tzinfo=UTC)


def _card(kind: str, thread: Any) -> Deadline | None:  # noqa: ANN401 - outside JSON
    if not isinstance(thread, dict):
        return None
    ident = thread.get("id")
    messages = [m for m in thread.get("messages") or [] if isinstance(m, dict)]
    if not isinstance(ident, str) or not _THREAD_ID.fullmatch(ident) or not messages:
        return None
    newest = messages[0]
    return Deadline(
        key=f"deadline:{ident}",
        kind=kind,
        sender=_sender(newest.get("sender")),
        subject=shown(newest.get("subject") or "(no subject)", 70),
        at=_date(newest.get("date")),
        gmail_url=f"https://mail.google.com/mail/#all/{ident}",
    )


class Deadlines:
    """The cards, read when asked at most every 3 hours and after each brief."""

    def __init__(
        self, reader: Reader, clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    ) -> None:
        self._reader = reader
        self._clock = clock
        self._found: list[Deadline] = []
        self._read_at: datetime | None = None
        self._task: asyncio.Task[None] | None = None

    def stale(self) -> bool:
        return self._read_at is None or self._clock() - self._read_at >= KEEP_FOR

    async def current(self, wait_s: float) -> list[Deadline]:
        """The cards now. A list older than 3 hours is read again in the background; this waits
        for that at most ``wait_s`` and then returns what it has (never an error)."""
        if self.stale():
            task = self.refresh()
            await asyncio.wait({task}, timeout=wait_s)
        return list(self._found)

    def refresh(self) -> asyncio.Task[None]:
        """Read the searches now (one read at a time)."""
        if self._task is None or self._task.done():
            self._task = asyncio.get_running_loop().create_task(self._read())
        return self._task

    async def _read(self) -> None:
        try:
            groups = await asyncio.gather(*(self._search(k, q) for k, q in SEARCHES.items()))
        except PollError as exc:  # not connected, no access, a rate limit: the connection card says
            log.info("home.deadlines_skipped", extra={"reason": str(exc)})
            self._found, self._read_at = [], None  # asked again next time: it may be connected
            return
        except Exception:
            log.exception("home.deadlines_failed")
            self._found, self._read_at = [], self._clock()
            return
        seen: dict[str, Deadline] = {}
        for card in (c for group in groups for c in group):
            seen.setdefault(card.key, card)  # one per thread: the first kind that found it
        newest = sorted(seen.values(), key=lambda c: c.at or datetime.min.replace(tzinfo=UTC))
        self._found = newest[::-1][:MAX_CARDS]
        self._read_at = self._clock()

    async def _search(self, kind: str, query: str) -> list[Deadline]:
        result = await self._reader.call(
            "gmail_search_threads", {"query": query, "pageSize": MAX_CARDS}, "Gmail"
        )
        return [c for t in listed(result, "threads", "Gmail") if (c := _card(kind, t))]
