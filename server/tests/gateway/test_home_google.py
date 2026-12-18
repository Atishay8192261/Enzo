"""Home's calendar and inbox widgets: Google read the way the brief reads it (read-only, no
model call), outside words shown as data, and a plain ask to connect Google until it is."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx2
import pytest

from enzo.brief import Briefs
from enzo.config import Settings
from enzo.gateway.app import create_app
from enzo.hooks.sources import PollError
from enzo.schedule import Background
from enzo.store.repository import Store
from tests.brief.test_brief import EVENTS, INBOX, NOW, TZ, Reader, brief, thread
from tests.gateway.test_feed import Rig
from tests.subagents.fakes import close_all


class Accounts:
    def __init__(self, *on: str) -> None:
        self.on = set(on)

    def connected(self, provider: str) -> bool:
        return provider in self.on


@pytest.fixture
async def rig(store: Store, tmp_path: Path) -> AsyncIterator[Rig]:
    try:
        yield Rig(store, tmp_path / "config")
    finally:
        await close_all()


def client(
    rig: Rig, reader: object, accounts: Accounts, *, demo: bool = False
) -> httpx2.AsyncClient:
    briefs = Briefs.__new__(Briefs)
    briefs.brief = brief(rig.store, rig.schedule, reader, NOW)
    background = Background(rig.schedule, rig.background.bus, rig.background.runner, briefs=briefs)
    app = create_app(
        Settings(env="test", config_dir=rig.config_dir, demo=demo),
        service=rig.helpers.service,
        background=background,
        accounts=accounts,  # type: ignore[arg-type]
    )
    return httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url="http://enzo")


async def widgets(c: httpx2.AsyncClient) -> dict[str, dict[str, Any]]:
    r = await c.get("/home", params={"timezone": TZ})
    assert r.status_code == 200, r.text
    return {p["key"]: p for p in r.json()["panels"] if p["key"] in {"calendar", "inbox"}}


async def test_until_google_is_connected_both_ask_for_it_and_nothing_is_read(rig: Rig) -> None:
    reader = Reader(calendar_list_events=EVENTS, gmail_search_threads=INBOX)
    async with client(rig, reader, Accounts()) as c:
        found = await widgets(c)
    assert {k: (p["asks"], p["blocks"], p["state"]) for k, p in found.items()} == {
        "calendar": ("google", [], "on"),
        "inbox": ("google", [], "on"),
    }
    # The widgets read nothing: any read was the brief's own (Home's "today"), never theirs.
    assert len([n for n, _ in reader.calls if n == "calendar_list_events"]) <= 1


async def test_once_connected_they_show_today_and_the_newest_unread_mail(rig: Rig) -> None:
    reader = Reader(calendar_list_events=EVENTS, gmail_search_threads=INBOX)
    async with client(rig, reader, Accounts("google")) as c:
        found = await widgets(c)
    calendar, inbox = found["calendar"], found["inbox"]
    assert calendar["asks"] is None
    rows = calendar["blocks"][0]["rows"]
    assert [r["title"] for r in rows] == ["Offsite", "Red-eye flight", "Standup", "Lunch"]
    assert rows[0]["value"] == "All day"
    assert rows[2]["value"].startswith("09:00")
    assert "Moved away" not in str(rows)  # a cancelled event is not on the day
    mail = inbox["blocks"][0]["rows"]
    assert (mail[0]["title"], mail[0]["detail"]) == ("Lunch on Friday?", "Bob Smith")
    assert inbox["count"] == str(len(INBOX["threads"]))


async def test_outside_words_stay_one_short_inert_line(rig: Rig) -> None:
    long = "A" * 200
    events = {"events": [{"id": "x", "summary": f"**{long}**\n[link](http://x)"}]}
    mail = {"threads": [thread(1, f"<b>{long}</b>", f'"{long}" <x@example.com>')]}
    reader = Reader(calendar_list_events=events, gmail_search_threads=mail)
    async with client(rig, reader, Accounts("google")) as c:
        found = await widgets(c)
    title = found["calendar"]["blocks"][0]["rows"][0]["title"]
    row = found["inbox"]["blocks"][0]["rows"][0]
    for words in (title, row["title"], row["detail"]):
        assert "\n" not in words
        assert len(words) <= 80
        assert not {"[", "]", "<", ">"} & set(words)  # inert: no link or tag survives


async def test_a_google_error_or_a_slow_answer_is_said_plainly(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    reader = Reader(
        calendar_list_events=PollError("Google said: token expired"),
        gmail_search_threads=RuntimeError("boom"),
    )
    async with client(rig, reader, Accounts("google")) as c:
        found = await widgets(c)
    assert (found["calendar"]["state"], found["calendar"]["reason"]) == (
        "failed",
        "Google said: token expired",
    )
    assert found["inbox"]["state"] == "failed"
    assert "boom" not in found["inbox"]["reason"]  # an unknown error never reaches the screen

    class Slow(Reader):
        async def call(self, name: str, args: dict[str, Any], service: str) -> Any:
            await asyncio.sleep(60)

    monkeypatch.setattr("enzo.gateway.home.GOOGLE_WAIT_S", 0.05)
    async with client(rig, Slow(), Accounts("google")) as c:
        found = await widgets(c)
    assert {p["state"] for p in found.values()} == {"failed"}
    assert "too long" in found["inbox"]["reason"]


async def test_a_hidden_widget_reads_nothing_and_the_demo_has_neither(rig: Rig) -> None:
    reader = Reader(calendar_list_events=EVENTS, gmail_search_threads=INBOX)
    async with client(rig, reader, Accounts("google")) as c:
        assert (await c.post("/home/panels/inbox/hide")).status_code == 204
        found = await widgets(c)
    assert found["inbox"]["hidden"] is True
    assert found["inbox"]["blocks"] == []
    unread = [a for n, a in reader.calls if n == "gmail_search_threads"]
    # Only the brief's own reads of the inbox (Home's "today"), none for the hidden widget.
    assert len([a for a in unread if "older_than" not in str(a["query"])]) == 1

    async with client(rig, reader, Accounts("google"), demo=True) as c:
        assert await widgets(c) == {}


async def test_a_reload_within_a_minute_does_not_ask_google_again(rig: Rig) -> None:
    reader = Reader(calendar_list_events=EVENTS, gmail_search_threads=INBOX)

    def reads() -> int:
        return sum(n == "calendar_list_events" for n, _ in reader.calls)

    async with client(rig, reader, Accounts("google")) as c:
        first = await widgets(c)
        after_one = reads()
        again = await widgets(c)
        # The second load reads the calendar once, for the brief's own headline; the widget
        # shows the answer it kept.
        assert reads() - after_one == after_one - 1
    assert again == first
