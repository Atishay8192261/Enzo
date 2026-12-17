"""Quiet hours (EZ-05, ADR 0071): reports make no notification at night; one note when it ends."""

import asyncio
import json
import uuid
import zoneinfo
from collections.abc import Iterator
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx2
import pytest
from fastapi import FastAPI

from enzo.accounts.vault import generate_key, open_vault
from enzo.agent.service import typed_zone
from enzo.brain.models import Message
from enzo.config import Settings
from enzo.gateway.app import _quiet, create_app
from enzo.phone import Phone, kind_of
from enzo.quiet import QUIET_FILE, QuietError, QuietHours, QuietState, Window
from enzo.schedule import Bus, Runner, Schedule, recurrence
from enzo.schedule.notify import WAITING_TITLE
from enzo.store.repository import Store

BERLIN = ZoneInfo("Europe/Berlin")


class Notes:
    """A desktop that records what it was asked to show."""

    def __init__(self) -> None:
        self.shown: list[tuple[str, str]] = []

    async def __call__(self, title: str, body: str) -> bool:
        self.shown.append((title, body))
        return True


def berlin(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=BERLIN).astimezone(UTC)


def quiet_in(tmp_path: Path, now: list[datetime], user_zone: str | None = "Europe/Berlin"):  # type: ignore[no-untyped-def]
    notes = Notes()

    async def zone() -> str | None:
        return user_zone

    return QuietHours(tmp_path, notes, zone, clock=lambda: now[0]), notes


def test_a_window_holds_its_hours_also_across_midnight() -> None:
    night = Window.parse("22:00", "7:30")
    assert night.words() == "22:00-07:30"
    assert [night.holds(time(h, m)) for h, m in [(21, 59), (22, 0), (3, 0), (7, 29), (7, 30)]] == [
        False,
        True,
        True,
        True,
        False,
    ]
    lunch = Window.parse("12:00", "13:00")
    assert [lunch.holds(time(h)) for h in (11, 12, 13)] == [False, True, False]
    for start, end in [("22:00", "22:00"), ("25:00", "07:00"), ("10pm", "07:00"), ("", "7:00")]:
        with pytest.raises(QuietError):
            Window.parse(start, end)


async def test_a_report_at_night_waits_and_one_note_comes_when_the_window_ends(
    tmp_path: Path,
) -> None:
    now = [berlin(7, 23)]
    quiet, notes = quiet_in(tmp_path, now)
    quiet.set("22:00", "07:30")
    report = quiet.gate()
    assert await report("Enzo: watch", "The price fell to 40") is False
    now[0] = berlin(8, 2)
    assert await report("Enzo: scheduled task", "Backup done") is False
    assert notes.shown == []  # nothing on the desktop at night
    assert quiet.read().held == 2
    assert await quiet.next_due() == berlin(8, 7, 30)  # the gateway stays up for the note
    now[0] = berlin(8, 7, 29)
    await quiet.tick(now[0])
    assert notes.shown == []
    now[0] = berlin(8, 7, 30)
    await quiet.tick(now[0])
    await quiet.tick(now[0])  # once only
    assert notes.shown == [("Enzo", "While you were away: 2 updates. See the Feed.")]
    assert quiet.read().held == 0
    assert await quiet.next_due() is None
    assert await report("Enzo: watch", "Back in stock") is True  # the day: as usual
    assert notes.shown[-1] == ("Enzo: watch", "Back in stock")


async def test_the_window_is_on_the_users_clock(tmp_path: Path) -> None:
    """22:30 in Berlin is 21:30 UTC: quiet for a user in Berlin, not for one in London."""
    now = [berlin(7, 22, 30)]
    in_berlin, _ = quiet_in(tmp_path / "b", now, "Europe/Berlin")
    in_london, _ = quiet_in(tmp_path / "l", now, "Europe/London")
    for quiet in (in_berlin, in_london):
        quiet.set("22:00", "07:00")
    assert await in_berlin.quiet_now()
    assert not await in_london.quiet_now()


async def test_without_a_known_zone_the_computers_own_clock_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # local_zone reads /etc/localtime, not TZ: stand in for a computer set to Tokyo.
    monkeypatch.setattr(recurrence, "local_zone", lambda: ZoneInfo("Asia/Tokyo"))
    now = [datetime(2026, 12, 7, 14, 0, tzinfo=UTC)]  # 23:00 in Tokyo, 14:00 in UTC
    quiet, _ = quiet_in(tmp_path, now, None)
    quiet.set("22:00", "07:00")
    assert await quiet.quiet_now()


def _zoneinfo_file(name: str) -> Path:
    return next(Path(d, name) for d in zoneinfo.TZPATH if Path(d, name).is_file())


@pytest.fixture
def zones(tmp_path: Path) -> Iterator[Path]:
    """A zone database like Ubuntu's full one: an alias is a copy with its zone's bytes (Eire and
    Europe/Dublin), and zone.tab names the zone."""
    root = tmp_path / "zoneinfo"
    for name, alias in [("Europe/Dublin", "Eire"), ("America/New_York", "US/Eastern")]:
        data = _zoneinfo_file(name).read_bytes()
        for each in (name, alias):
            (root / each).parent.mkdir(parents=True, exist_ok=True)
            (root / each).write_bytes(data)
    (root / "zone.tab").write_text(
        "# country\tcoordinates\tTZ\tcomments\n"
        "IE\t+5320-00615\tEurope/Dublin\n"
        "US\t+404251-0740023\tAmerica/New_York\tEastern (most areas)\n",
        encoding="utf-8",
    )
    zoneinfo.reset_tzpath([str(root)])
    recurrence._zones_by_data.cache_clear()
    yield root
    zoneinfo.reset_tzpath()
    recurrence._zones_by_data.cache_clear()


@pytest.mark.parametrize(
    ("how", "name"),
    [
        ("link", "America/New_York"),
        ("link", "US/Eastern"),
        ("copy", "America/New_York"),
        ("copy", "Europe/Dublin"),
    ],
)
def test_the_computers_zone_is_read_however_the_system_keeps_it(
    zones: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, how: str, name: str
) -> None:
    """macOS and most Linux link /etc/localtime into the zone database, and a link keeps the
    name it points at. Some Linux images copy the file instead. A copy once read as UTC, so a
    computer in New York got its reports at night; then a copy of Dublin read as Eire."""
    localtime = tmp_path / "localtime"
    if how == "link":
        localtime.symlink_to(zones / name)
    else:
        localtime.write_bytes((zones / name).read_bytes())
    monkeypatch.setattr(recurrence, "LOCALTIME", localtime)
    assert recurrence.local_zone().key == name


def test_a_copy_that_is_no_zone_reads_as_utc(
    zones: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    localtime = tmp_path / "localtime"
    localtime.write_bytes(b"not a zone")
    monkeypatch.setattr(recurrence, "LOCALTIME", localtime)
    assert recurrence.local_zone().key == "UTC"


async def typed_from(
    store: Store, where: str, origin: str = "user", at: datetime | None = None
) -> uuid.UUID:
    """A user message sent from ``where`` (typed by the user unless ``origin`` says otherwise)
    at ``at`` (now by default: tests share one database, and the newest sent one counts)."""
    chat = await store.create_conversation(title="zones")
    sent = Message.user("hello")
    when = (at or datetime.now(UTC)).isoformat(timespec="seconds")
    context = f"[sent {when}; timezone: {where}; device: phone]"
    typed = sent.model_copy(update={"parts": (*sent.parts, Message.user(context).parts[0])})
    marked = None if origin == "user" else (0, origin)
    await store.save_turn(chat, messages=[typed, Message.assistant("ok")], marked=marked)
    return chat


async def test_the_zone_is_the_one_the_user_last_wrote_from(store: Store) -> None:
    for where in ("Asia/Tokyo", "America/Chicago"):
        await typed_from(store, where)
        assert await typed_zone(store) == where
    await typed_from(store, "Asia/Kolkata", origin="schedule")  # a scheduled run, not the user
    assert await typed_zone(store) == "America/Chicago"


async def test_a_reply_that_ends_late_does_not_bring_back_an_older_zone(store: Store) -> None:
    """A turn is saved when its reply ends: a long reply to an older message from London can be
    saved after a newer message from Tokyo. The message sent last counts, not the one saved last."""
    now = datetime.now(UTC) + timedelta(seconds=5)
    await typed_from(store, "Asia/Tokyo", at=now)  # sent last, its short reply ended first
    await typed_from(store, "Europe/London", at=now - timedelta(minutes=1))  # saved last
    assert await typed_zone(store) == "Asia/Tokyo"


async def test_forking_an_older_chat_does_not_overwrite_the_newest_typed_zone(
    store: Store,
) -> None:
    older = await typed_from(store, "Europe/Berlin")
    await typed_from(store, "America/Chicago")
    assert await typed_zone(store) == "America/Chicago"

    await store.fork(older)
    assert await typed_zone(store) == "America/Chicago"


async def test_off_keeps_nothing_waiting_and_a_broken_file_means_no_quiet_hours(
    tmp_path: Path,
) -> None:
    now = [berlin(7, 23)]
    quiet, notes = quiet_in(tmp_path, now)
    quiet.set("22:00", "07:00")
    await quiet.gate()("Enzo: helper", "Done")
    assert quiet.off() == 1
    await quiet.tick(now[0])
    assert notes.shown == []  # the update is in the Feed; no note for a window that is gone
    assert await quiet.gate()("Enzo: helper", "Done") is True
    (tmp_path / QUIET_FILE).write_text("{not json", encoding="utf-8")
    assert quiet.read().window is None
    assert await quiet.gate()("Enzo: helper", "Again") is True


@pytest.mark.parametrize(
    "bad",
    [
        "[]",
        '"22:00"',
        "null",
        '{"start": "22:00", "end": "07:00", "extra": 1}',
        '{"held": -1}',
        '{"held": true}',
        '{"held": "1"}',
        '{"held": 1}',
        '{"start": "22:00"}',
        '{"start": 2200, "end": "07:00"}',
        '{"start": "25:00", "end": "07:00"}',
        '{"start": "22:00", "end": "22:00"}',
    ],
)
def test_malformed_stored_quiet_json_falls_back_and_subsequent_update_succeeds(
    tmp_path: Path, bad: str
) -> None:
    now = [berlin(7, 23)]
    quiet, _ = quiet_in(tmp_path, now)
    (tmp_path / QUIET_FILE).write_text(bad, encoding="utf-8")
    assert quiet.read() == QuietState(None, 0)

    saved = quiet.set("22:00", "07:30")
    assert saved == Window.parse("22:00", "07:30")
    assert quiet.read() == QuietState(saved, 0)


async def test_a_reminder_set_for_the_night_still_notifies(store: Store, tmp_path: Path) -> None:
    """The gateway's own wiring: reminders keep the plain notifier, reports get the gate."""
    await typed_from(store, "Europe/Berlin")
    now = [berlin(7, 23, 15)]
    notes = Notes()
    schedule = Schedule(store.engine)
    runner = Runner(schedule, Bus(), notify=notes, clock=lambda: now[0])
    app = FastAPI()
    reports = _quiet(app, Settings(env="test", config_dir=tmp_path), store, runner, notes)
    quiet: QuietHours = app.state.quiet
    quiet.set("22:00", "07:30")
    made = await schedule.remind(
        "Take the bread out", at=now[0], timezone="Europe/Berlin", now=now[0] - timedelta(hours=1)
    )
    await reports("Enzo: watch", "The price fell")
    await runner.tick()
    assert notes.shown == [("Enzo reminder", "Take the bread out")]
    assert quiet.read().held == 1
    assert made.id > 0
    now[0] = berlin(8, 7, 45)
    await runner.tick()  # the runner drives the note when the window ends
    assert notes.shown[1:] == [("Enzo", "While you were away: 1 update. See the Feed.")]


async def test_the_gateway_shows_sets_and_turns_off_quiet_hours(
    store: Store, tmp_path: Path
) -> None:
    del store  # the database is up for the app
    app = create_app(Settings(env="test", config_dir=tmp_path))
    app.state.quiet = QuietHours(tmp_path, Notes(), _none)
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://enzo") as c:
        assert (await c.get("/quiet")).json() == {**OFF, "held": 0}
        saved = await c.put("/quiet", json={"start": "22:00", "end": "7:30"})
        assert saved.json() == {**OFF, "start": "22:00", "end": "07:30", "held": 0}
        bad = await c.put("/quiet", json={"start": "22:00", "end": "22:00"})
        assert bad.status_code == 422
        assert "differ" in bad.json()["detail"]
        assert (await c.get("/quiet")).json()["start"] == "22:00"
        assert (await c.delete("/quiet")).json() == {**OFF, "held": 0}


OFF: dict[str, object] = {"start": None, "end": None, "days": [], "feed_only": []}


async def _none() -> str | None:
    return None


class PausedZone:
    """A zone lookup that waits until let go, so a test can change the setting meanwhile."""

    def __init__(self) -> None:
        self.asked = asyncio.Event()
        self.go = asyncio.Event()

    async def __call__(self) -> str | None:
        self.asked.set()
        await self.go.wait()
        return "Europe/Berlin"


async def test_quiet_hours_turned_off_during_a_tick_stay_off_and_send_no_note(
    tmp_path: Path,
) -> None:
    now = [berlin(8, 9)]  # the window is over, two updates waited
    notes = Notes()
    lookup = PausedZone()
    quiet = QuietHours(tmp_path, notes, lookup, clock=lambda: now[0])
    (tmp_path / QUIET_FILE).write_text('{"start": "22:00", "end": "07:30", "held": 2}\n')
    tick = asyncio.create_task(quiet.tick(now[0]))
    await lookup.asked.wait()
    assert quiet.off() == 2  # the user is told the two are in the Feed
    lookup.go.set()
    await tick
    assert quiet.read() == QuietState(None, 0)  # the window is not written back
    assert notes.shown == []


async def test_quiet_hours_turned_off_while_a_report_is_held_leave_a_readable_setting(
    tmp_path: Path,
) -> None:
    now = [berlin(7, 23)]
    notes = Notes()
    lookup = PausedZone()
    quiet = QuietHours(tmp_path, notes, lookup, clock=lambda: now[0])
    quiet.set("22:00", "07:30")
    gate = quiet.gate()

    async def send() -> bool:
        return await gate("Enzo: watch", "The price fell to 40")

    report = asyncio.create_task(send())
    await lookup.asked.wait()
    quiet.off()
    lookup.go.set()
    assert await report is True  # no quiet hours any more: it shows
    assert notes.shown == [("Enzo: watch", "The price fell to 40")]
    assert quiet.read() == QuietState(None, 0)


@pytest.mark.parametrize(
    ("now", "due"),
    [
        # 2026-11-01 in New York: 01:00-02:00 happens twice (EDT, then EST).
        (datetime(2026, 11, 1, 5, 15, tzinfo=UTC), datetime(2026, 11, 1, 5, 30, tzinfo=UTC)),
        (datetime(2026, 11, 1, 6, 15, tzinfo=UTC), datetime(2026, 11, 1, 6, 30, tzinfo=UTC)),
        (datetime(2026, 11, 1, 6, 30, tzinfo=UTC), datetime(2026, 11, 2, 6, 30, tzinfo=UTC)),
    ],
    ids=["first-01:15", "second-01:15", "second-end"],
)
async def test_the_end_of_quiet_hours_is_never_past_on_the_night_clocks_go_back(
    tmp_path: Path, now: datetime, due: datetime
) -> None:
    clock = [now]
    quiet, _ = quiet_in(tmp_path, clock, "America/New_York")
    (tmp_path / QUIET_FILE).write_text('{"start": "22:00", "end": "01:30", "held": 1}\n')
    assert await quiet.next_due() == due


async def test_a_note_missed_while_asleep_waits_for_the_next_window_to_end(
    tmp_path: Path,
) -> None:
    # Policy (ADR 0071 #6): quiet hours never notify, whatever the note is about. A laptop that
    # slept through Saturday morning and wakes on Saturday night keeps Friday's count, adds the
    # night's reports to it, and tells all of them in one note when this window ends.
    now = [berlin(11, 23)]
    quiet, notes = quiet_in(tmp_path, now)
    quiet.set("22:00", "07:30")
    report = quiet.gate()
    assert await report("Enzo: watch", "Friday") is False
    now[0] = berlin(12, 23)  # wakes on Saturday, inside the next window
    await quiet.tick(now[0])
    assert notes.shown == []
    assert await report("Enzo: watch", "Saturday") is False
    assert quiet.read().held == 2
    assert await quiet.next_due() == berlin(13, 7, 30)
    now[0] = berlin(13, 7, 30)
    await quiet.tick(now[0])
    assert notes.shown == [("Enzo", "While you were away: 2 updates. See the Feed.")]


# Nudge controls (R3-02, ADR 0095): quiet days and Feed-only kinds.

WEEKEND = ("sat", "sun")


async def test_a_quiet_day_with_no_window_holds_reports_and_one_note_comes_at_its_end(
    tmp_path: Path,
) -> None:
    now = [berlin(12, 12)]  # Saturday noon
    quiet, notes = quiet_in(tmp_path, now)
    quiet.set_days(["sat", "sun"])
    assert quiet.read().window is None
    assert await quiet.quiet_now()
    report = quiet.gate()
    assert await report("Enzo: watch", "The price fell") is False
    assert notes.shown == []
    assert quiet.read().held == 1
    assert await quiet.next_due() == berlin(14, 0)  # Monday's first minute
    now[0] = berlin(13, 23, 59)
    await quiet.tick(now[0])
    assert notes.shown == []
    now[0] = berlin(14, 0)
    await quiet.tick(now[0])
    await quiet.tick(now[0])
    assert notes.shown == [("Enzo", "While you were away: 1 update. See the Feed.")]
    assert not await quiet.quiet_now()
    assert await report("Enzo: watch", "Monday") is True


async def test_a_window_running_into_quiet_days_sends_one_note_at_the_true_end(
    tmp_path: Path,
) -> None:
    now = [berlin(11, 23)]  # Friday night
    quiet, notes = quiet_in(tmp_path, now)
    quiet.set("22:00", "07:30")
    quiet.set_days(WEEKEND)
    assert await quiet.gate()("Enzo: watch", "Friday night") is False
    assert await quiet.next_due() == berlin(14, 7, 30)  # not Saturday 07:30
    for at in (berlin(12, 7, 30), berlin(12, 12), berlin(13, 12), berlin(14, 7, 29)):
        now[0] = at
        await quiet.tick(at)
        assert notes.shown == []
    now[0] = berlin(14, 7, 30)
    await quiet.tick(now[0])
    assert notes.shown == [("Enzo", "While you were away: 1 update. See the Feed.")]


async def test_a_window_that_ends_on_an_ordinary_day_still_ends_there(tmp_path: Path) -> None:
    now = [berlin(10, 23)]  # Thursday night: Friday is not a quiet day
    quiet, _ = quiet_in(tmp_path, now)
    quiet.set("22:00", "07:30")
    quiet.set_days(WEEKEND)
    await quiet.gate()("Enzo: watch", "x")
    assert await quiet.next_due() == berlin(11, 7, 30)


async def test_quiet_days_are_on_the_users_clock(tmp_path: Path) -> None:
    """Saturday 01:00 in Berlin is still Friday in New York."""
    now = [berlin(12, 1)]
    in_berlin, _ = quiet_in(tmp_path / "b", now, "Europe/Berlin")
    in_new_york, _ = quiet_in(tmp_path / "n", now, "America/New_York")
    for quiet in (in_berlin, in_new_york):
        quiet.set_days(["sat"])
    assert await in_berlin.quiet_now()
    assert not await in_new_york.quiet_now()


@pytest.mark.parametrize(
    ("window", "days", "now", "due"),
    [
        # New York, 2026-11-01 (a Sunday): clocks go back, the day is 25 hours long.
        (
            None,
            ["sun"],
            datetime(2026, 11, 1, 17, 0, tzinfo=UTC),
            datetime(2026, 11, 2, 5, 0, tzinfo=UTC),
        ),
        # Saturday night's window ends at Sunday's first 01:30 (05:30 UTC); Sunday is not quiet.
        (
            ("22:00", "01:30"),
            ["sat"],
            datetime(2026, 11, 1, 3, 0, tzinfo=UTC),
            datetime(2026, 11, 1, 5, 30, tzinfo=UTC),
        ),
        # The same window and a quiet Sunday: the quiet day's end, 25 hours on, then the window
        # is over (its next start is 22:00).
        (
            ("22:00", "01:30"),
            ["sat", "sun"],
            datetime(2026, 11, 1, 3, 0, tzinfo=UTC),
            datetime(2026, 11, 2, 6, 30, tzinfo=UTC),
        ),
    ],
    ids=["long-day", "window-fold", "window-then-day"],
)
async def test_quiet_days_and_windows_end_on_the_utc_timeline_when_clocks_go_back(
    tmp_path: Path,
    window: tuple[str, str] | None,
    days: list[str],
    now: datetime,
    due: datetime,
) -> None:
    clock = [now]
    quiet, notes = quiet_in(tmp_path, clock, "America/New_York")
    if window:
        quiet.set(*window)
    quiet.set_days(days)
    await quiet.gate()("Enzo: watch", "x")
    assert quiet.read().held == 1
    assert await quiet.next_due() == due
    await quiet.tick(due - timedelta(minutes=1))
    assert notes.shown == []
    await quiet.tick(due)
    assert len(notes.shown) == 1


async def test_quiet_that_never_ends_has_no_end_to_wait_for(tmp_path: Path) -> None:
    now = [berlin(12, 12)]
    quiet, _ = quiet_in(tmp_path, now)
    quiet.set_days(["mon", "tue", "wed", "thu", "fri", "sat", "sun"])
    await quiet.gate()("Enzo: watch", "x")
    assert await quiet.next_due() is None


async def test_a_feed_only_kind_never_notifies_and_is_never_counted(tmp_path: Path) -> None:
    now = [berlin(8, 12)]
    quiet, notes = quiet_in(tmp_path, now)
    quiet.set_feed_only(["watch"])
    report = quiet.gate()
    assert await report("Enzo: watch", "At noon") is False  # no quiet hours at all
    assert await report("Enzo: helper", "A helper") is True  # other kinds as ever
    assert notes.shown == [("Enzo: helper", "A helper")]
    quiet.set("22:00", "07:30")
    now[0] = berlin(8, 23)
    assert await report("Enzo: watch", "At night") is False
    assert quiet.read().held == 0  # not counted
    assert await report("Enzo: helper", "At night") is False
    assert quiet.read().held == 1  # a held kind is
    assert await quiet.next_due() == berlin(9, 7, 30)
    now[0] = berlin(9, 8)
    await quiet.tick(now[0])
    assert notes.shown[-1] == ("Enzo", "While you were away: 1 update. See the Feed.")
    assert await report("Enzo: watch", "Morning") is False  # still never
    quiet.set_feed_only([])
    assert await report("Enzo: watch", "Notify again") is True


async def test_every_feed_only_kind_is_named_by_the_title_the_code_uses(tmp_path: Path) -> None:
    now = [berlin(8, 12)]
    quiet, notes = quiet_in(tmp_path, now)
    kinds = {
        "brief": "Enzo: your daily brief",
        "watch": "Enzo: watch",
        "email": "Enzo: email",
        "helper": "Enzo: helper",
        "workflow": "Enzo: workflow",
        "task": "Enzo: scheduled task",
    }
    assert quiet.set_feed_only(list(kinds)) == tuple(kinds)
    for title in kinds.values():
        assert await quiet.gate()(title, "x") is False
    assert notes.shown == []


async def test_a_reminder_and_waiting_for_you_are_never_feed_only(tmp_path: Path) -> None:
    now = [berlin(8, 12)]
    quiet, notes = quiet_in(tmp_path, now)
    quiet.set_feed_only(["brief", "watch", "email", "helper", "workflow", "task"])
    for name in ("reminder", "waiting", "Enzo reminder", WAITING_TITLE):
        with pytest.raises(QuietError):
            quiet.set_feed_only([name])
    assert await quiet.gate()(WAITING_TITLE, "Approve?") is True
    assert await quiet.gate()("Enzo reminder", "Bread") is True  # unknown titles notify
    assert [t for t, _ in notes.shown] == [WAITING_TITLE, "Enzo reminder"]


async def test_the_phone_follows_the_gate(tmp_path: Path) -> None:
    posts: list[httpx2.Request] = []

    def relay(request: httpx2.Request) -> httpx2.Response:
        posts.append(request)
        return httpx2.Response(200, json={"id": "x"})

    http = httpx2.AsyncClient(transport=httpx2.MockTransport(relay))
    ntfy = Phone(tmp_path / "config", open_vault(tmp_path / "vault", generate_key()), http)
    ntfy.turn_on()
    now = [berlin(12, 12)]  # Saturday noon
    notes = Notes()

    async def zone() -> str | None:
        return "Europe/Berlin"

    quiet = QuietHours(tmp_path, ntfy.alongside(notes, kind_of), zone, clock=lambda: now[0])
    report = quiet.gate()
    quiet.set_feed_only(["watch"])
    assert await report("Enzo: watch", "Feed only") is False
    assert (posts, notes.shown) == ([], [])  # no desktop, no ping
    quiet.set_days(["sat"])
    assert await report("Enzo: helper", "A quiet day") is False
    assert (posts, notes.shown) == ([], [])
    now[0] = berlin(14, 12)  # Monday
    assert await report("Enzo: helper", "Weekday") is True
    assert (len(posts), len(notes.shown)) == (1, 1)
    assert await report("Enzo: watch", "Feed only") is False
    assert len(posts) == 1


def test_an_older_quiet_json_reads_as_no_days_and_no_feed_only_kinds(tmp_path: Path) -> None:
    now = [berlin(7, 23)]
    quiet, _ = quiet_in(tmp_path, now)
    (tmp_path / QUIET_FILE).write_text('{"start": "22:00", "end": "07:00", "held": 1}\n')
    state = quiet.read()
    assert state == QuietState(Window.parse("22:00", "07:00"), 1)
    assert (state.days, state.feed_only) == ((), ())


def test_days_and_feed_only_kinds_are_stored_in_week_and_list_order_and_survive_a_change(
    tmp_path: Path,
) -> None:
    quiet, _ = quiet_in(tmp_path, [berlin(7, 23)])
    assert quiet.set_days(["sun", " Sat ", "sat"]) == ("sat", "sun")
    assert quiet.set_feed_only(["task", "brief", "task"]) == ("brief", "task")
    quiet.set("22:00", "07:00")
    state = quiet.read()
    assert (state.days, state.feed_only) == (("sat", "sun"), ("brief", "task"))
    assert json.loads((tmp_path / QUIET_FILE).read_text()) == {
        "held": 0,
        "start": "22:00",
        "end": "07:00",
        "days": ["sat", "sun"],
        "feed_only": ["brief", "task"],
    }
    quiet.off()
    assert quiet.read() == QuietState(None, 0)


def test_taking_away_the_last_of_the_quiet_drops_what_waited(tmp_path: Path) -> None:
    quiet, _ = quiet_in(tmp_path, [berlin(12, 12)])
    quiet.set_days(["sat"])
    (tmp_path / QUIET_FILE).write_text('{"days": ["sat"], "held": 2}\n')
    quiet.set_days([])
    assert quiet.read() == QuietState(None, 0)
    assert json.loads((tmp_path / QUIET_FILE).read_text()) == {"held": 0}  # a readable file


@pytest.mark.parametrize(
    "bad",
    [
        '{"days": "sat"}',
        '{"days": ["saturday"]}',
        '{"days": [6]}',
        '{"feed_only": ["reminder"]}',
        '{"feed_only": "watch"}',
        '{"feed_only": [1]}',
        '{"held": 1}',
        '{"feed_only": ["watch"], "held": 1}',
    ],
)
def test_malformed_days_and_feed_only_fall_back_to_no_quiet(tmp_path: Path, bad: str) -> None:
    quiet, _ = quiet_in(tmp_path, [berlin(7, 23)])
    (tmp_path / QUIET_FILE).write_text(bad, encoding="utf-8")
    assert quiet.read() == QuietState(None, 0)


@pytest.mark.parametrize("bad", [["someday"], ["saturday"], [""], ["weekends"]])
def test_a_bad_day_is_refused_in_words(tmp_path: Path, bad: list[str]) -> None:
    quiet, _ = quiet_in(tmp_path, [berlin(7, 23)])
    with pytest.raises(QuietError, match="mon, tue, wed, thu, fri, sat or sun"):
        quiet.set_days(bad)


def test_a_bad_kind_is_refused_in_words(tmp_path: Path) -> None:
    quiet, _ = quiet_in(tmp_path, [berlin(7, 23)])
    with pytest.raises(QuietError, match="brief, watch, email, helper, workflow or task"):
        quiet.set_feed_only(["news"])


async def test_the_gateway_sets_days_and_feed_only_kinds_and_keeps_the_rest(
    store: Store, tmp_path: Path
) -> None:
    del store
    app = create_app(Settings(env="test", config_dir=tmp_path))
    app.state.quiet = QuietHours(tmp_path, Notes(), _none)
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://enzo") as c:
        await c.put("/quiet", json={"start": "22:00", "end": "07:30"})
        days = await c.put("/quiet", json={"days": ["sun", "sat"]})
        assert days.json() == {
            **OFF,
            "start": "22:00",
            "end": "07:30",
            "days": ["sat", "sun"],
            "held": 0,
        }
        kinds = await c.put("/quiet", json={"feed_only": ["watch", "brief"]})
        assert kinds.json() == {
            "start": "22:00",
            "end": "07:30",
            "days": ["sat", "sun"],
            "feed_only": ["brief", "watch"],
            "held": 0,
        }
        window = await c.put("/quiet", json={"start": "23:00", "end": "06:00"})
        assert window.json()["days"] == ["sat", "sun"]
        assert window.json()["feed_only"] == ["brief", "watch"]
        cleared = await c.put("/quiet", json={"days": []})
        assert cleared.json()["days"] == []
        assert (await c.get("/quiet")).json()["feed_only"] == ["brief", "watch"]
        assert (await c.delete("/quiet")).json() == {**OFF, "held": 0}


async def test_the_gateway_refuses_bad_names_in_words_and_changes_nothing(
    store: Store, tmp_path: Path
) -> None:
    del store
    app = create_app(Settings(env="test", config_dir=tmp_path))
    app.state.quiet = QuietHours(tmp_path, Notes(), _none)
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://enzo") as c:
        await c.put("/quiet", json={"days": ["sat"]})
        day = await c.put("/quiet", json={"days": ["someday"]})
        assert day.status_code == 422
        assert "mon, tue, wed, thu, fri, sat or sun" in day.json()["detail"]
        kind = await c.put("/quiet", json={"feed_only": ["reminder"]})
        assert kind.status_code == 422
        assert "brief, watch, email, helper, workflow or task" in kind.json()["detail"]
        half = await c.put("/quiet", json={"start": "22:00"})
        assert half.status_code == 422
        assert "start and an end" in half.json()["detail"]
        both = await c.put("/quiet", json={"days": ["sun"], "feed_only": ["nope"]})
        assert both.status_code == 422
        assert (await c.get("/quiet")).json()["days"] == ["sat"]  # nothing half-applied
