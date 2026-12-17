# ruff: noqa: RUF001 - the brief writes times with an en dash
"""The daily brief (ADR 0053): put together in code from the calendar, unread email, what is due,
goals and birthdays; one at a time; delivered on the reminders' clock; outside words inert."""

from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import update

from enzo.agent.loop import ApprovalNeeded
from enzo.agent.service import ConversationService, TurnMeta
from enzo.brain import Message, ToolCall
from enzo.brain.fake import ScriptedBrain
from enzo.brief import Brief, Briefs, brief_tools
from enzo.brief.compose import UNREAD, shown
from enzo.connectors.mcp import McpResult
from enzo.context import conversation_var, timezone_var
from enzo.goals.store import Goals
from enzo.hooks.sources import PollError
from enzo.people.records import Birthday
from enzo.people.store import People
from enzo.people.tracked import Tracked
from enzo.schedule import Bus, Event, Schedule
from enzo.store.repository import Store
from enzo.store.schema import GoalEventRow, GoalRow
from enzo.tools import ToolRegistry
from tests.agent.test_loop import make_router
from tests.connectors.test_google import google
from tests.gateway.test_feed import Rig
from tests.hooks.test_sources import Site
from tests.subagents.fakes import close_all

TZ = "America/Los_Angeles"
LA = ZoneInfo(TZ)
NOW = datetime(2026, 12, 4, 7, 30, tzinfo=LA)  # Fri 4 Dec, 07:30 in Los Angeles


def la(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=LA)


class Reader:
    """Google's read-only tools, as the brief sees them: answers by tool name."""

    def __init__(self, **answers: object) -> None:
        self.answers = answers
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def call(self, name: str, args: dict[str, Any], service: str) -> McpResult:
        self.calls.append((name, args))
        if name == "gmail_search_threads" and "older_than" in str(args.get("query")):
            found = self.answers.get("waiting", {})  # mail that has waited a few days
        else:
            found = self.answers[name]
        if isinstance(found, Exception):
            raise found
        return McpResult(text="The result is in the structured data.", data=found)


def thread(n: int, subject: str, sender: str) -> dict[str, Any]:
    return {"id": f"t{n}", "messages": [{"id": f"m{n}", "subject": subject, "sender": sender}]}


EVENTS = {
    "events": [
        {
            "id": "e1",
            "summary": "Standup",
            "start": {"dateTime": "2026-12-04T09:00:00-08:00"},
            "end": {"dateTime": "2026-12-04T09:30:00-08:00"},
        },
        {"id": "e2", "summary": "Offsite", "start": {"date": "2026-12-04"}},
        {
            "id": "e3",
            "summary": "Moved away",
            "status": "cancelled",
            "start": {"dateTime": "2026-12-04T11:00:00-08:00"},
        },
        {
            "id": "e4",
            "summary": "Red-eye flight",
            "start": {"dateTime": "2026-12-03T22:00:00-08:00"},
            "end": {"dateTime": "2026-12-04T06:00:00-08:00"},
        },
        {
            "id": "e5",
            "summary": "Lunch",
            "start": {"dateTime": "2026-12-04T20:00:00Z"},  # 12:00 in Los Angeles
            "end": {"dateTime": "2026-12-04T21:00:00Z"},
        },
    ]
}
INBOX = {
    "threads": [
        thread(1, "Lunch on Friday?", "Bob Smith <bob@example.com>"),
        thread(2, "Invoice 42", "billing@example.com"),
        thread(3, "Trip photos", '"Carol" <carol@example.com>'),
        {
            "id": "t4",
            "messages": [  # newest first: the reply is what is waiting
                {"id": "m4b", "subject": "Re: plans", "sender": "dan@example.com"},
                {"id": "m4a", "subject": "plans", "sender": "me@example.com"},
            ],
        },
        thread(5, "Your order shipped", "shop@example.com"),
        thread(6, "Newsletter", "news@example.com"),
    ]
}


@pytest.fixture
def schedule(store: Store) -> Schedule:
    return Schedule(store.engine)


def brief(store: Store, schedule: Schedule, reader: object, now: datetime = NOW) -> Brief:
    return Brief(
        schedule=schedule,
        goals=Goals(store.engine, schedule=schedule),
        people=People(store.engine),
        tracked=Tracked(store.engine),
        reader=reader,  # type: ignore[arg-type]
        clock=lambda: now,
    )


async def seed(store: Store, schedule: Schedule) -> None:
    """What Enzo knows: something due today and tomorrow, goals, birthdays, and a brief."""
    await schedule.remind("Call mom", at=la(4, 12), timezone=TZ, now=NOW)
    await schedule.remind("Buy milk", at=la(5, 9), timezone=TZ, now=NOW)  # tomorrow
    await schedule.schedule_task("Check the weather", at=la(4, 18), timezone=TZ, now=NOW)
    await schedule.set_brief(at=la(4, 7, 30), timezone=TZ, repeat="daily", now=NOW)
    goals = Goals(store.engine, schedule=schedule)
    await goals.create(
        "Renew passport", steps=["Book a photo", "Send the form"], due_on=date(2026, 12, 2)
    )
    await goals.create("Ship v1", due_on=date(2026, 12, 4))
    await goals.create("Learn piano", due_on=date(2026, 12, 20))  # not soon
    await goals.create("Read more")  # no date
    people = People(store.engine)
    await people.note(name="Priya", birthday=Birthday(12, 4, 1990))
    await people.note(name="Sam", birthday=Birthday(12, 10))
    await people.note(name="Lee", birthday=Birthday(12, 11))  # a week away: not this week


async def test_the_brief_says_the_day_in_a_few_short_parts(
    store: Store, schedule: Schedule
) -> None:
    await seed(store, schedule)
    reader = Reader(calendar_list_events=EVENTS, gmail_search_threads=INBOX)
    made = await brief(store, schedule, reader).compose(TZ)
    assert made.headline == (
        "Fri 4 Dec: 4 events, 6 unread emails, 2 things due, 2 goals due soon, "
        "2 birthdays this week."
    )
    assert made.text == "\n".join(
        [
            made.headline,
            "",
            "Calendar today",
            "- All day: Offsite",
            "- Until 06:00: Red-eye flight",
            "- 09:00–09:30 Standup",
            "- 12:00–13:00 Lunch",
            "",
            "Due today",
            "- 12:00 Reminder: Call mom",
            "- 18:00 Task: Check the weather",
            "",
            "Unread email",
            "- “Lunch on Friday?” from Bob Smith",
            "- “Invoice 42” from billing@example.com",
            "- “Trip photos” from Carol",
            "- “Re: plans” from dan@example.com",
            "- “Your order shipped” from shop@example.com",
            "- and 1 more",
            "",
            "Goals due soon",
            "- Renew passport: was due Wed 2 Dec (2 steps left)",
            "- Ship v1: due today",
            "",
            "Birthdays this week",
            "- Priya: today, turns 36",
            "- Sam: Thu 10 Dec",
        ]
    )
    # Read only, and only today, in the user's own clock (Google asks for local times).
    assert reader.calls == [
        (
            "calendar_list_events",
            {
                "startTime": "2026-12-04T00:00:00",
                "endTime": "2026-12-05T00:00:00",
                "timeZone": TZ,
                "pageSize": 50,
            },
        ),
        ("gmail_search_threads", {"query": UNREAD, "pageSize": 20}),
        (
            "gmail_search_threads",
            {"query": WAITING_QUERY, "pageSize": 10},
        ),  # 5 free lines + the 5 shown
    ]


def timed(n: int, title: str, start: str, end: str, **more: Any) -> dict[str, Any]:
    return {
        "id": f"c{n}",
        "summary": title,
        "start": {"dateTime": f"2026-12-04T{start}:00-08:00"},
        "end": {"dateTime": f"2026-12-04T{end}:00-08:00"},
        **more,
    }


async def test_overlapping_events_are_listed_once_as_clashes(
    store: Store, schedule: Schedule
) -> None:
    """Gemini's agent flags a scheduling conflict unasked; the brief does it in code."""
    me_declined = [{"email": "me@example.com", "self": True, "responseStatus": "declined"}]
    events = {
        "events": [
            timed(1, "Standup", "09:00", "10:00"),
            timed(2, "Dentist", "09:30", "10:30"),
            timed(3, "Review", "10:30", "11:00"),  # starts as the dentist ends: no clash
            timed(4, "Focus time", "09:00", "12:00", transparency="transparent"),  # free
            timed(5, "Old sync", "09:15", "09:45", attendees=me_declined),  # declined
            {"id": "c6", "summary": "Offsite", "start": {"date": "2026-12-04"}},  # all day
        ]
    }
    reader = Reader(calendar_list_events=events, gmail_search_threads={})
    made = await brief(store, schedule, reader).compose(TZ)
    assert made.headline.startswith("Fri 4 Dec: 6 events, 1 clash, 0 unread emails")
    assert "Overlapping\n- 09:00 Standup and 09:30 Dentist" in made.text
    assert made.text.count(" and ") == 1  # one pair, said once


async def test_three_events_at_once_are_each_pair(store: Store, schedule: Schedule) -> None:
    events = {
        "events": [
            timed(1, "A", "14:00", "15:00"),
            timed(2, "B", "14:10", "14:40"),
            timed(3, "C", "14:30", "16:00"),
        ]
    }
    reader = Reader(calendar_list_events=events, gmail_search_threads={})
    made = await brief(store, schedule, reader).compose(TZ)
    assert "3 clashes" in made.headline
    assert "Overlapping\n- 14:00 A and 14:10 B\n- 14:00 A and 14:30 C\n- 14:10 B and 14:30 C" in (
        made.text
    )


async def test_a_quiet_day_still_says_what_was_checked(store: Store, schedule: Schedule) -> None:
    reader = Reader(calendar_list_events={}, gmail_search_threads={})
    made = await brief(store, schedule, reader).compose(TZ)
    assert made.text == (
        "Fri 4 Dec: 0 events, 0 unread emails.\n\n"
        "Calendar today\n- Nothing on your calendar.\n\nUnread email\n- None."
    )
    many = {"threads": [thread(n, f"Note {n}", "a@example.com") for n in range(20)]}
    made = await brief(
        store, schedule, Reader(calendar_list_events={}, gmail_search_threads=many)
    ).compose(TZ)
    assert made.headline == "Fri 4 Dec: 0 events, 20 unread emails+."  # there may be more


async def test_a_part_that_cannot_be_read_says_why_and_the_rest_still_comes(
    store: Store, schedule: Schedule, caplog: pytest.LogCaptureFixture
) -> None:
    await schedule.remind("Call mom", at=la(4, 12), timezone=TZ, now=NOW)
    missing = PollError(
        "Google Calendar is not connected (or this access was not granted): /login google",
        stop="auth",
    )
    reader = Reader(calendar_list_events=missing, gmail_search_threads=RuntimeError("boom"))
    made = await brief(store, schedule, reader).compose(TZ)
    assert made.text == (
        "Fri 4 Dec: 1 thing due.\n\n"
        "Due today\n- 12:00 Reminder: Call mom\n\n"
        "Not included\n"
        f"- Calendar: {missing}\n"
        "- Email: Enzo could not read it (see enzo logs)."
    )
    assert "brief.part_failed" in caplog.text


async def test_a_conversation_shows_its_unread_message_not_a_newer_reply(
    store: Store, schedule: Schedule
) -> None:
    """Gmail returns whole conversations: the newest message may be the user's own read reply
    (PR #103 review). The brief names the newest unread one; it counts conversations, as
    Gmail's own inbox does."""
    convo = {
        "id": "t1",
        "messageCount": 3,
        "messages": [
            {
                "id": "m3",
                "subject": "Re: Offer",
                "sender": "Me <me@example.com>",
                "labelIds": ["SENT"],
            },
            {
                "id": "m2",
                "subject": "Offer",
                "sender": "Dana <d@example.com>",
                "labelIds": ["UNREAD", "INBOX"],
            },
            {
                "id": "m1",
                "subject": "Offer",
                "sender": "Sam <s@example.com>",
                "labelIds": ["UNREAD", "INBOX"],
            },
        ],
    }
    reader = Reader(calendar_list_events={}, gmail_search_threads={"threads": [convo]})
    made = await brief(store, schedule, reader).compose(TZ)
    assert "“Offer” from Dana" in made.text
    assert "Me" not in made.text.split("\n\n", 1)[1]
    assert made.headline.endswith("1 unread email.")


async def test_outside_words_stay_inert_one_line_each(store: Store, schedule: Schedule) -> None:
    """An email's subject or an event's title is someone else's text: never a link, an image,
    markup or a new line in the brief, whatever it holds."""
    nasty = (
        "[Reset your password](https://evil.example) ![x](https://evil.example/p.png) "
        "<img src=x>\n- Fake line `code` \\"
    )
    reader = Reader(
        calendar_list_events={
            "events": [{"id": "e", "summary": nasty, "start": {"date": "2026-12-04"}}]
        },
        gmail_search_threads={"threads": [thread(1, nasty, f"{nasty} <x@example.com>")]},
    )
    made = await brief(store, schedule, reader).compose(TZ)
    body = made.text.split("\n\n", 1)[1]
    for mark in ("[", "]", "<", ">", "`", "\\"):
        assert mark not in body, mark
    assert len(made.text.splitlines()) == 7  # headline, blank, 2, blank, 2: nothing added
    assert shown("a\x1b[31m\u202eb", 80) == "a (31m b"  # escapes and controls go too


async def test_through_the_google_tools_it_reads_the_real_shapes(
    store: Store, schedule: Schedule, tmp_path: Path
) -> None:
    connectors, fake, _ = await google(tmp_path)
    sources = Site({}).sources(ToolRegistry(await connectors.tools()))
    fake.events["ev1"]["start"] = {"dateTime": "2026-12-04T10:00:00-08:00"}
    fake.events["ev1"]["end"] = {"dateTime": "2026-12-04T10:30:00-08:00"}
    made = await brief(store, schedule, sources).compose(TZ)
    assert "- 10:00–10:30 Team sync" in made.text
    assert "- “Lunch on Friday?” from bob@example.com" in made.text
    services = [(c[0], c[1]) for c in fake.calls]
    assert services == [
        ("calendar", "list_events"),
        ("gmail", "search_threads"),
        ("gmail", "search_threads"),  # unread, then the mail that has waited
    ]


# Loose ends (ADR 0085): what has stalled, not what is due.

WAITING_QUERY = (
    "in:inbox is:unread older_than:3d newer_than:14d -category:promotions -category:social"
)


def clock() -> datetime:
    return datetime.now(UTC)


async def age(store: Store, goal_id: int, days: int) -> None:
    """Make a goal (and what was recorded on it) `days` old: the store stamps real time."""
    then = clock() - timedelta(days=days, minutes=1)
    async with store.engine.begin() as conn:
        await conn.execute(update(GoalRow).where(GoalRow.id == goal_id).values(created_at=then))
        await conn.execute(
            update(GoalEventRow).where(GoalEventRow.goal_id == goal_id).values(created_at=then)
        )


async def loose(store: Store, schedule: Schedule, reader: object | None = None) -> str:
    reader = reader or Reader(calendar_list_events={}, gmail_search_threads={})
    return (await brief(store, schedule, reader, clock()).compose(TZ)).text


async def test_a_goal_with_no_progress_for_two_weeks_is_a_loose_end(
    store: Store, schedule: Schedule
) -> None:
    goals = Goals(store.engine, schedule=schedule)
    old = await goals.create("Launch site")
    edge = await goals.create("Just stale")
    fresh = await goals.create("Fresh goal")
    await age(store, old.id, 16)
    await age(store, edge.id, 14)
    await age(store, fresh.id, 13)
    reader = Reader(calendar_list_events={}, gmail_search_threads={})
    made = await brief(store, schedule, reader, clock()).compose(TZ)
    assert made.headline.endswith(": 0 events, 0 unread emails, 2 loose ends.")
    stalled = "(close it with /goals if it is done)"
    assert made.text.endswith(
        f"\n\nLoose ends\n- Launch site: no progress for 16 days {stalled}\n"
        f"- Just stale: no progress for 14 days {stalled}"
    )
    assert "Fresh goal" not in made.text


async def test_recent_progress_keeps_a_goal_off_the_list(store: Store, schedule: Schedule) -> None:
    goals = Goals(store.engine, schedule=schedule)
    goal = await goals.create("Launch site", steps=["Design", "Build"])
    await age(store, goal.id, 30)
    assert "Loose ends" in await loose(store, schedule)
    await goals.progress(goal.id, done=[1], evidence="Said so", basis="user_confirmed")
    assert "Loose ends" not in await loose(store, schedule)


async def test_a_goal_already_due_soon_is_not_repeated(store: Store, schedule: Schedule) -> None:
    goals = Goals(store.engine, schedule=schedule)
    today = clock().astimezone(LA).date()
    soon = await goals.create("Renew passport", due_on=today + timedelta(days=3))
    late = await goals.create("File taxes", due_on=today - timedelta(days=2))
    far = await goals.create("Learn piano", due_on=today + timedelta(days=30))
    for g in (soon, late, far):
        await age(store, g.id, 20)
    text = await loose(store, schedule)
    assert "- Renew passport: due " in text
    assert "Learn piano: no progress for 20 days" in text
    assert text.count("Renew passport") == 1
    assert text.count("File taxes") == 1


async def test_a_tracked_item_past_its_date_is_a_loose_end(
    store: Store, schedule: Schedule
) -> None:
    tracked = Tracked(store.engine)
    today = clock().astimezone(LA).date()
    await tracked.track("Drill", kind="lent", due_on=today - timedelta(days=2))
    await tracked.track("Book", kind="lent", due_on=today)
    await tracked.track("Camera", kind="borrowed")
    text = await loose(store, schedule)
    assert f"Loose ends\n- Drill (lent): was due {today - timedelta(days=2):%a %-d %b}" in text
    assert "Book" not in text
    assert "Camera" not in text


async def test_at_most_five_loose_ends_are_shown(store: Store, schedule: Schedule) -> None:
    goals = Goals(store.engine, schedule=schedule)
    for n in range(7):
        await age(store, (await goals.create(f"Goal {n}")).id, 20)
    reader = Reader(
        calendar_list_events={},
        gmail_search_threads={},
        waiting={"threads": [thread(1, "Contract", "Bob <bob@example.com>")]},
    )
    made = await brief(store, schedule, reader, clock()).compose(TZ)
    section = made.text.split("Loose ends\n", 1)[1]
    assert len(section.splitlines()) == 5
    assert "Contract" not in made.text  # no room left, so the mail is not even asked for
    assert made.headline.endswith("5 loose ends.")
    assert [c[1]["query"] for c in reader.calls if c[0] == "gmail_search_threads"] == [UNREAD]


async def test_mail_that_has_waited_is_a_loose_end_read_only(
    store: Store, schedule: Schedule
) -> None:
    goals = Goals(store.engine, schedule=schedule)
    await age(store, (await goals.create("Launch site")).id, 20)
    reader = Reader(
        calendar_list_events={},
        gmail_search_threads={},
        waiting={
            "threads": [
                thread(1, "Contract [sign](https://evil.example)", "Bob <bob@example.com>"),
                thread(2, "Invoice 42", "billing@example.com"),
            ]
        },
    )
    made = await brief(store, schedule, reader, clock()).compose(TZ)
    assert made.text.split("Loose ends\n", 1)[1] == (
        "- Launch site: no progress for 20 days (close it with /goals if it is done)\n"
        "- “Contract (sign)(https://evil.example)” from Bob (waiting on you)\n"
        "- “Invoice 42” from billing@example.com (waiting on you)"
    )
    assert made.headline.endswith("3 loose ends.")
    waiting = [c for c in reader.calls if c[1].get("query") == WAITING_QUERY]
    assert waiting == [("gmail_search_threads", {"query": WAITING_QUERY, "pageSize": 4})]
    assert {c[0] for c in reader.calls} <= {"calendar_list_events", "gmail_search_threads"}


async def test_waiting_mail_already_under_unread_email_is_not_repeated(
    store: Store, schedule: Schedule
) -> None:
    reader = Reader(
        calendar_list_events={},
        gmail_search_threads={"threads": [thread(1, "Contract", "Bob <bob@example.com>")]},
        waiting={
            "threads": [
                thread(1, "Contract", "Bob <bob@example.com>"),
                thread(2, "Invoice 42", "billing@example.com"),
            ]
        },
    )
    made = await brief(store, schedule, reader, clock()).compose(TZ)
    assert made.text.split("Loose ends\n", 1)[1] == (
        "- “Invoice 42” from billing@example.com (waiting on you)"
    )
    waiting = [c for c in reader.calls if c[1].get("query") == WAITING_QUERY]
    assert waiting == [("gmail_search_threads", {"query": WAITING_QUERY, "pageSize": 6})]


async def test_without_gmail_there_is_no_mail_part_and_no_section(
    store: Store, schedule: Schedule
) -> None:
    missing = PollError("Gmail is not connected: /login google", stop="auth")
    reader = Reader(calendar_list_events={}, gmail_search_threads=missing)
    made = await brief(store, schedule, reader, clock()).compose(TZ)
    assert "Loose ends" not in made.text
    assert "loose end" not in made.headline
    assert [c[1].get("query") for c in reader.calls if c[0] == "gmail_search_threads"] == [UNREAD]


async def test_a_mail_read_error_is_listed_under_not_included(
    store: Store, schedule: Schedule
) -> None:
    reader = Reader(
        calendar_list_events={}, gmail_search_threads={}, waiting=PollError("Gmail said no")
    )
    made = await brief(store, schedule, reader, clock()).compose(TZ)
    assert "Not included\n- Loose ends: Gmail said no" in made.text


async def test_one_loose_end_is_singular(store: Store, schedule: Schedule) -> None:
    goals = Goals(store.engine, schedule=schedule)
    await age(store, (await goals.create("Launch site")).id, 20)
    reader = Reader(calendar_list_events={}, gmail_search_threads={})
    made = await brief(store, schedule, reader, clock()).compose(TZ)
    assert made.headline.endswith("0 unread emails, 1 loose end.")


# One at a time, on the reminders' clock.


async def test_a_new_brief_replaces_the_old_and_weekdays_skip_the_weekend(
    schedule: Schedule,
) -> None:
    first, replaced = await schedule.set_brief(
        at=la(4, 7, 30), timezone=TZ, repeat="daily", now=NOW
    )
    assert replaced == []
    assert first.next_run_at == la(4, 7, 30)
    second, replaced = await schedule.set_brief(
        at=la(4, 8), timezone=TZ, repeat="weekdays", now=la(4, 9)
    )
    assert [j.id for j in replaced] == [first.id]
    assert second.next_run_at == la(7, 8)  # past 08:00 on Friday: Monday next
    assert second.schedule == "every weekday at 08:00"
    assert [j.id for j in await schedule.active()] == [second.id]


async def test_only_the_brief_worker_claims_a_brief(schedule: Schedule) -> None:
    made, _ = await schedule.set_brief(at=la(4, 7, 30), timezone=TZ, repeat="daily", now=NOW)
    later = la(4, 7, 31)
    assert await schedule.claim_due(later) == []  # not a reminder
    assert await schedule.claim_tasks(later) == []  # not an agent task
    (start,) = await schedule.claim_tasks(later, kind="brief")
    assert start.job.id == made.id
    assert await schedule.claim_tasks(later, kind="brief") == []  # it is running


class Heard(Bus):
    def __init__(self) -> None:
        super().__init__()
        self.heard: list[Event] = []

    def publish(self, event: Event) -> None:
        self.heard.append(event)


async def test_a_due_brief_arrives_in_its_chat_live_and_as_a_notification(
    store: Store, schedule: Schedule
) -> None:
    chat = await store.create_conversation("main", "Morning")
    token = conversation_var.set(str(chat))
    try:
        made, _ = await schedule.set_brief(at=la(4, 7, 30), timezone=TZ, repeat="daily", now=NOW)
    finally:
        conversation_var.reset(token)
    notes: list[tuple[str, str]] = []

    async def notify(title: str, body: str) -> bool:
        notes.append((title, body))
        return True

    bus = Heard()
    reader = Reader(calendar_list_events={}, gmail_search_threads={})
    briefs = Briefs(schedule, brief(store, schedule, reader), bus, notify=notify)
    await briefs.tick(la(4, 10))  # the computer slept through 07:30
    await briefs.settle()
    (notice,) = await schedule.delivered(chat)
    assert (notice.kind, notice.outcome, notice.late) == ("brief", "reported", True)
    assert notice.text.startswith("Fri 4 Dec: 0 events, 0 unread emails.\n\nCalendar today")
    late = "Fri 4 Dec: 0 events, 0 unread emails. (late: due Fri 07:30, Enzo wasn't running)"
    assert notes == [("Enzo: your daily brief", late)]
    (event,) = bus.heard
    assert event.kind == "brief"
    assert event.data["words"] == late
    assert event.data["text"] == notice.text
    assert event.data["conversation_id"] == str(chat)
    assert (event.data["late"], event.data["due"]) == (True, "Fri 07:30")
    again = await schedule.get(made.id)
    assert again is not None
    assert again.next_run_at == la(5, 7, 30)  # tomorrow; the missed one came once


async def test_a_brief_that_breaks_is_recorded_and_tomorrows_still_comes(
    store: Store, schedule: Schedule
) -> None:
    made, _ = await schedule.set_brief(at=la(4, 7, 30), timezone=TZ, repeat="daily", now=NOW)

    class Broken(Brief):
        async def compose(self, timezone: str) -> Any:
            raise RuntimeError("boom")

    broken = Broken(
        schedule=schedule, goals=Goals(store.engine), people=People(store.engine), reader=Reader()
    )
    briefs = Briefs(schedule, broken, Heard())
    (start,) = await schedule.claim_tasks(la(4, 7, 30), kind="brief")
    end = await briefs.run(start)
    assert end.outcome == "failed"
    job = await schedule.get(made.id)
    assert job is not None
    assert (job.status, job.next_run_at) == ("active", la(5, 7, 30))


# The tools: setting one asks first, with what it reads; the brief now is outside content.


async def test_setting_the_brief_asks_with_what_it_reads(store: Store, schedule: Schedule) -> None:
    reader = Reader(calendar_list_events={}, gmail_search_threads={})
    pokes: list[int] = []
    tools = ToolRegistry(
        brief_tools(schedule, brief(store, schedule, reader), on_set=lambda: pokes.append(1))
    )
    set_it, show = tools.get("set_daily_brief"), tools.get("show_brief")
    assert set_it is not None
    assert show is not None
    assert set_it.requires_approval
    assert not show.requires_approval
    assert show.untrusted_output
    params = set_it.params(at=time(7, 30), days="weekdays")
    assert set_it.summary is not None
    assert set_it.summary(params) == (
        "Send you a daily brief every weekday at 07:30, in this chat and as a notification: "
        "today's calendar and unread email (read only, when Google is connected), what is due "
        "today, goals due soon and birthdays this week. It runs until you cancel it, makes no "
        "model call, and replaces any brief set before."
    )
    token = timezone_var.set(TZ)
    try:
        first = await set_it.handler(params)
        second = await set_it.handler(set_it.params(at=time(6, 0)))
        now = await show.handler(show.params())
    finally:
        timezone_var.reset(token)
    assert second.replaced == [first.id]
    assert second.schedule == "every day at 06:00"
    assert pokes == [1, 1]
    assert now.text.startswith("Fri 4 Dec: 0 events")


async def test_an_approved_brief_keeps_the_zone_the_user_asked_in(
    store: Store, schedule: Schedule, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Approving is a separate request that resumes the turn: the time the card showed is the
    user's, never the gateway's own zone (PR #103 review). It holds for every approved tool."""
    monkeypatch.setattr("enzo.schedule.tools.local_zone", lambda: ZoneInfo("Asia/Tokyo"))
    reader = Reader(calendar_list_events={}, gmail_search_threads={})
    brain = ScriptedBrain(
        [
            Message.assistant(
                tool_calls=(
                    ToolCall(id="b1", name="set_daily_brief", arguments_json='{"at": "07:30"}'),
                )
            ),
            Message.assistant("Set."),
        ]
    )
    svc = ConversationService(
        store,
        make_router(brain),
        ToolRegistry(brief_tools(schedule, brief(store, schedule, reader))),
    )
    chat = await store.create_conversation("main")
    first = [e async for e in await svc.send(chat, "brief me at 7:30", TurnMeta(timezone=TZ))]
    (card,) = [e.request for e in first if isinstance(e, ApprovalNeeded)]
    await store.decide(chat, card.id, approved=True)
    timezone_var.set(None)  # the approval arrives as a request of its own
    [e async for e in await svc.resume(chat)]
    (job,) = [j for j in await schedule.active() if j.kind == "brief" and j.conversation_id == chat]
    assert job.timezone == TZ
    assert job.schedule == "every day at 07:30"


# The gateway: the brief now, and where one arrived (its chat and the feed).


async def test_the_gateway_says_the_brief_now_and_shows_one_that_arrived(
    store: Store, tmp_path: Path
) -> None:
    rig = Rig(store, tmp_path / "config")
    try:
        async with rig.client() as c:
            assert (await c.get("/brief")).status_code == 503  # no brief running here
        reader = Reader(calendar_list_events={}, gmail_search_threads={})
        made = brief(store, rig.schedule, reader)
        rig.background = replace(
            rig.background, briefs=Briefs(rig.schedule, made, rig.background.bus)
        )
        chat = await rig.chat("Morning")
        text = "Fri 4 Dec: 0 events.\n\nCalendar today\n- Nothing on your calendar."
        await rig.run(chat, "brief", text, "reported", 1)
        async with rig.client() as c:
            now = await c.get("/brief", params={"timezone": TZ})
            notices = (await c.get(f"/conversations/{chat}/scheduled")).json()
            items = (await c.get("/feed")).json()["items"]
    finally:
        await close_all()
    assert now.status_code == 200
    assert now.json() == {
        "headline": "Fri 4 Dec: 0 events, 0 unread emails.",
        "text": (await made.compose(TZ)).text,
    }
    assert [(n["kind"], n["task"], n["text"], n["outcome"]) for n in notices] == [
        ("brief", None, text, "reported")
    ]
    assert [(i["kind"], i["text"], i["chat_title"]) for i in items] == [("brief", text, "Morning")]
