"""The daily brief, put together in code (ADR 0053): no model call, so it is free, the same
every time, and nothing it reads (an email's subject, an event's title) can steer anything.

It reads today's calendar and unread email through the connected Google account's read-only
tools (the same path a watch uses, §8.3), and Enzo's own records: what is due today, goals due
soon, birthdays this week. A part that cannot be read says why in one line; the rest still
comes. Outside words are shown as data: one line each, cut short, with nothing that would turn
into a link or markup in the apps.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Protocol

from enzo.connectors.mcp import McpResult
from enzo.goals.store import Goals
from enzo.hooks.sources import PollError, listed
from enzo.people.store import People
from enzo.people.tracked import Tracked
from enzo.schedule.recurrence import zone
from enzo.schedule.store import Schedule
from enzo.tools.registry import plain_words

log = logging.getLogger("enzo.brief")

#: Unread emails asked for, and shown by subject.
EMAILS_READ = 20
EMAILS_SHOWN = 5
#: Goals due within this many days (or already past) are shown.
GOALS_AHEAD = 7
#: Birthdays within this many days, today included.
BIRTHDAYS_AHEAD = 7
#: Unread email in the inbox, whenever it came.
UNREAD = "is:unread in:inbox"

#: Loose ends (ADR 0085): an open goal with no progress for this many days...
GOAL_STALE_DAYS = 14
#: ...unread inbox mail older than this many days is "waiting on you", up to this old...
MAIL_WAITING_DAYS = 3
MAIL_FORGOTTEN_DAYS = 14
#: ...and at most this many lines in all.
LOOSE_ENDS_MAX = 5
WAITING = (
    f"in:inbox is:unread older_than:{MAIL_WAITING_DAYS}d newer_than:{MAIL_FORGOTTEN_DAYS}d "
    "-category:promotions -category:social"
)

#: Characters that would make a link, an image or markup out of outside words.
_INERT = str.maketrans({"[": "(", "]": ")", "<": "(", ">": ")", "`": "'", "\\": "/"})


class Reader(Protocol):
    """Reads through a connected account's read-only tools (``hooks.sources.Sources``)."""

    async def call(self, name: str, args: dict[str, Any], service: str) -> McpResult: ...


@dataclass(frozen=True, slots=True)
class Inbox:
    count: int
    #: There may be more unread than were read.
    more: bool
    #: The newest few: "“Lunch on Friday?” from Bob".
    lines: list[str]
    #: The threads those lines show, so a loose end does not repeat one (ADR 0085).
    shown: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class Agenda:
    #: Today's events, one line each, in order.
    lines: list[str]
    #: Pairs of busy events that overlap: "09:00 Standup and 09:30 Dentist".
    clashes: list[str]


@dataclass(frozen=True, slots=True)
class Composed:
    #: "Fri 5 Dec: 3 events, 4 unread emails." Plain words: the notification and the feed.
    headline: str
    #: The whole brief: the headline, then a few short sections. Reads as plain text and as
    #: Markdown alike.
    text: str


def shown(text: object, limit: int = 80) -> str:
    """Outside words on one line, short, inert in Markdown."""
    return plain_words(str(text or ""), limit).translate(_INERT)


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else many or one + 's'}"


class Brief:
    def __init__(
        self,
        *,
        schedule: Schedule,
        goals: Goals,
        people: People,
        reader: Reader,
        tracked: Tracked | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._schedule = schedule
        self._goals = goals
        self._people = people
        self._tracked = tracked
        self._reader = reader
        self._clock = clock

    async def compose(self, timezone: str) -> Composed:  # noqa: PLR0912 - one line per part
        now = self._clock().astimezone(zone(timezone))
        today = now.date()
        missing: list[str] = []
        calendar, email = await asyncio.gather(
            self._part("Calendar", missing, self._calendar(today, timezone)),
            self._part("Email", missing, self._email()),
        )
        due = await self._part("Due today", missing, self._due(today, timezone))
        goals = await self._part("Goals", missing, self._goals_due(today))
        birthdays = await self._part("Birthdays", missing, self._birthdays(today))
        loose = await self._part("Loose ends", missing, self._loose_ends(now, mail=email))

        counts: list[str] = []
        if calendar is not None:
            counts.append(_plural(len(calendar.lines), "event"))
            if calendar.clashes:
                counts.append(_plural(len(calendar.clashes), "clash", "clashes"))
        if email is not None:
            counts.append(_plural(email.count, "unread email") + ("+" if email.more else ""))
        if due:
            counts.append(_plural(len(due), "thing", "things") + " due")
        if goals:
            counts.append(_plural(len(goals), "goal") + " due soon")
        if birthdays:
            counts.append(_plural(len(birthdays), "birthday") + " this week")
        if loose:
            counts.append(_plural(len(loose), "loose end"))
        headline = f"{now:%a %-d %b}: {', '.join(counts) if counts else 'nothing on record'}."

        sections: list[tuple[str, list[str]]] = []
        if calendar is not None:
            sections.append(("Calendar today", calendar.lines or ["Nothing on your calendar."]))
            if calendar.clashes:
                sections.append(("Overlapping", calendar.clashes))
        if due:
            sections.append(("Due today", due))
        if email is not None:
            sections.append(("Unread email", email.lines or ["None."]))
        if goals:
            sections.append(("Goals due soon", goals))
        if birthdays:
            sections.append(("Birthdays this week", birthdays))
        if loose:
            sections.append(("Loose ends", loose))
        if missing:
            sections.append(("Not included", missing))
        body = "\n\n".join(
            "\n".join([title, *(f"- {line}" for line in lines)]) for title, lines in sections
        )
        return Composed(headline, f"{headline}\n\n{body}" if body else headline)

    async def _part[T](self, label: str, missing: list[str], work: Awaitable[T]) -> T | None:
        """One part of the brief; one that cannot be read says why, and the rest still comes."""
        try:
            found: T = await work
        except PollError as exc:
            missing.append(f"{label}: {shown(exc, 160)}")
            return None
        except Exception:
            log.exception("brief.part_failed", extra={"part": label})
            missing.append(f"{label}: Enzo could not read it (see enzo logs).")
            return None
        return found

    async def _events(self, today: date, timezone: str) -> list[dict[str, Any]]:
        start = datetime.combine(today, time())
        args = {
            "startTime": start.isoformat(),
            "endTime": (start + timedelta(days=1)).isoformat(),
            "timeZone": timezone,
            "pageSize": 50,
        }
        events = listed(
            await self._reader.call("calendar_list_events", args, "Google Calendar"), "events"
        )
        return [e for e in events if isinstance(e, dict) and e.get("status") != "cancelled"]

    async def _threads(self) -> list[dict[str, Any]]:
        result = await self._reader.call(
            "gmail_search_threads", {"query": UNREAD, "pageSize": EMAILS_READ}, "Gmail"
        )
        return [t for t in listed(result, "threads", "Gmail") if isinstance(t, dict)]

    async def agenda(self, timezone: str, *, limit: int = 60) -> list[tuple[str, str]]:
        """Today's events for Home's calendar widget, in order: (when, title), the title as
        data (one line, cut at ``limit``, inert). Read-only, like the brief."""
        today = self._clock().astimezone(zone(timezone)).date()
        found = []
        for event in await self._events(today, timezone):
            title = shown(event.get("summary") or "(untitled)", limit)
            key, line = _event_line(event, title, today, timezone)
            when = line.removesuffix(title).rstrip(": ").strip() or "All day"
            found.append((key, when[:24], title))
        return [(when, title) for _, when, title in sorted(found)]

    async def unread(self, *, limit: int = 60) -> tuple[list[tuple[str, str]], int, bool]:
        """Home's inbox widget: the newest unread threads as (subject, sender), how many are
        unread, and whether there may be more than were read. Read-only, like the brief."""
        threads = await self._threads()
        rows = [row for t in threads[:EMAILS_SHOWN] if (row := _thread_row(t, limit))]
        return rows, len(threads), len(threads) >= EMAILS_READ

    async def _calendar(self, today: date, timezone: str) -> Agenda:
        found: list[tuple[str, str]] = []
        timed: list[_Timed] = []
        for event in await self._events(today, timezone):
            title = shown(event.get("summary") or "(untitled)", 70)
            found.append(_event_line(event, title, today, timezone))
            if (span := _busy_span(event, timezone)) is not None:
                timed.append(_Timed(*span, title))
        return Agenda([line for _, line in sorted(found)], _clashes(timed))

    async def _email(self) -> Inbox:
        threads = await self._threads()
        lines = [line for t in threads[:EMAILS_SHOWN] if (line := _thread_line(t))]
        if len(threads) > EMAILS_SHOWN:
            lines.append(f"and {len(threads) - EMAILS_SHOWN} more")
        listed_ids = frozenset(str(t.get("id")) for t in threads[:EMAILS_SHOWN] if t.get("id"))
        return Inbox(len(threads), len(threads) >= EMAILS_READ, lines, listed_ids)

    async def _loose_ends(self, now: datetime, *, mail: Inbox | None) -> list[str]:
        """What has stalled (ADR 0085): goals, tracked items past their date, and, when the
        unread email could be read (Gmail is connected), mail waiting on the user that the
        unread part did not already show."""
        lines = await self._stalled(now)
        if mail is not None and len(lines) < LOOSE_ENDS_MAX:
            lines += await self._waiting(LOOSE_ENDS_MAX - len(lines), mail.shown)
        return lines[:LOOSE_ENDS_MAX]

    async def _stalled(self, now: datetime) -> list[str]:
        today = now.date()
        stale: list[tuple[int, str]] = []
        for g in await self._goals.open():
            if _due_soon(g.due_on, today):
                continue  # already under "Goals due soon"
            last = max([g.created_at, *(e.recorded_at for e in g.history)])
            days = (now - last).days
            if days >= GOAL_STALE_DAYS:
                stale.append(
                    (
                        days,
                        f"{shown(g.title)}: no progress for {days} days "
                        "(close it with /goals if it is done)",
                    )
                )
        lines = [line for _, line in sorted(stale, key=lambda s: -s[0])]  # the longest first
        if self._tracked is not None:
            for t in await self._tracked.open():
                if t.due_on is not None and t.due_on < today:
                    lines.append(f"{shown(t.title)} ({t.what}): was due {t.due_on:%a %-d %b}")
        return lines

    async def _waiting(self, room: int, skip: frozenset[str]) -> list[str]:
        """Unread inbox mail that has waited a few days, read like the unread part (read-only),
        leaving out the threads already listed under "Unread email"."""
        result = await self._reader.call(
            "gmail_search_threads", {"query": WAITING, "pageSize": room + len(skip)}, "Gmail"
        )
        threads = [t for t in listed(result, "threads", "Gmail") if isinstance(t, dict)]
        fresh = [t for t in threads if str(t.get("id")) not in skip]
        found = (_thread_line(t) for t in fresh[:room])
        return [f"{line} (waiting on you)" for line in found if line]

    async def _due(self, today: date, timezone: str) -> list[str]:
        lines = []
        for job in await self._schedule.active():
            if job.kind == "brief" or job.next_run_at is None:
                continue
            at = job.next_run_at.astimezone(zone(timezone))
            if at.date() == today:
                what = "Reminder" if job.kind == "reminder" else "Task"
                lines.append(f"{at:%H:%M} {what}: {shown(job.text)}")
        return lines

    async def _goals_due(self, today: date) -> list[str]:
        lines = []
        for g in await self._goals.open():
            if g.due_on is None or not _due_soon(g.due_on, today):
                continue
            if g.due_on < today:
                when = f"was due {g.due_on:%a %-d %b}"
            else:
                when = "due today" if g.due_on == today else f"due {g.due_on:%a %-d %b}"
            left = f" ({_plural(len(g.remaining), 'step')} left)" if g.remaining else ""
            lines.append(f"{shown(g.title)}: {when}{left}")
        return lines

    async def _birthdays(self, today: date) -> list[str]:
        found: list[tuple[date, str]] = []
        for p in await self._people.all():
            born = p.birthday
            if born is None:
                continue
            day = born.on(today.year)
            if day < today:
                day = born.on(today.year + 1)
            if (day - today).days >= BIRTHDAYS_AHEAD:
                continue
            when = "today" if day == today else f"{day:%a %-d %b}"
            turns = f", turns {day.year - born.year}" if born.year else ""
            found.append((day, f"{shown(p.name, 40)}: {when}{turns}"))
        return [line for _, line in sorted(found)]


def _due_soon(due: date | None, today: date) -> bool:
    return due is not None and due <= today + timedelta(days=GOALS_AHEAD)


def _thread_row(thread: dict[str, Any], limit: int = 70) -> tuple[str, str] | None:
    """A thread's newest unread message: (subject, sender), both as data."""
    messages = [m for m in thread.get("messages") or [] if isinstance(m, dict)]
    if not messages:
        return None
    # Gmail lists a conversation's newest message first; it may be the user's own read
    # reply, so the newest unread one (the labels missing: the newest).
    unread = [m for m in messages if "UNREAD" in (m.get("labelIds") or [])]
    newest = (unread or messages)[0]
    return shown(newest.get("subject") or "(no subject)", limit), _sender(newest.get("sender"))


def _thread_line(thread: dict[str, Any]) -> str | None:
    row = _thread_row(thread)
    return None if row is None else f"“{row[0]}” from {row[1]}"


def _sender(raw: object) -> str:
    """ "Bob Smith <bob@example.com>" → "Bob Smith"; a bare address stays as it is."""
    words = str(raw or "").strip()
    name = words.split("<", 1)[0].strip().strip('"') if "<" in words else ""
    return shown(name or words or "someone", 40)


def _event_line(event: dict[str, Any], title: str, today: date, timezone: str) -> tuple[str, str]:
    """A sort key and a line: "09:00–09:30 Standup", or "All day: Offsite"."""  # noqa: RUF002
    start, end = event.get("start") or {}, event.get("end") or {}
    if not isinstance(start, dict) or not start.get("dateTime"):
        return ("", f"All day: {title}")
    tz = zone(timezone)
    try:
        begins = datetime.fromisoformat(str(start["dateTime"])).astimezone(tz)
        raw_end = end.get("dateTime") if isinstance(end, dict) else None
        ends = datetime.fromisoformat(str(raw_end)).astimezone(tz) if raw_end else None
    except ValueError:
        return ("~", f"{shown(start.get('dateTime'), 30)} {title}")
    until = f"–{ends:%H:%M}" if ends and ends.date() == today else ""  # noqa: RUF001
    if begins.date() < today:
        return ("", f"Until {ends:%H:%M}: {title}" if until else f"All day: {title}")
    return (f"{begins:%H:%M}", f"{begins:%H:%M}{until} {title}")


@dataclass(frozen=True, slots=True)
class _Timed:
    begins: datetime
    ends: datetime
    title: str


def _busy_span(event: dict[str, Any], timezone: str) -> tuple[datetime, datetime] | None:
    """When a timed event keeps the user busy; None for an all-day one, one marked free
    ("transparent"), one the user declined, or one whose times cannot be read."""
    if event.get("transparency") == "transparent":
        return None
    guests = event.get("attendees")
    if isinstance(guests, list) and any(
        isinstance(g, dict) and g.get("self") and g.get("responseStatus") == "declined"
        for g in guests
    ):
        return None
    start, end = event.get("start"), event.get("end")
    if not isinstance(start, dict) or not isinstance(end, dict):
        return None
    try:
        tz = zone(timezone)
        begins = datetime.fromisoformat(str(start["dateTime"])).astimezone(tz)
        ends = datetime.fromisoformat(str(end["dateTime"])).astimezone(tz)
    except (KeyError, ValueError):
        return None
    return (begins, ends) if ends > begins else None


def _clashes(timed: list[_Timed]) -> list[str]:
    """Each pair of busy events that overlap, earliest first: "09:00 Standup and 09:15 Call".
    Back-to-back (one ends as the next begins) is not a clash."""
    ordered = sorted(timed, key=lambda t: (t.begins, t.ends))
    return [
        f"{a.begins:%H:%M} {a.title} and {b.begins:%H:%M} {b.title}"
        for i, a in enumerate(ordered)
        for b in ordered[i + 1 :]
        if b.begins < a.ends
    ]
