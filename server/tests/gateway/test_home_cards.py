"""Home cards that come to you (ADR 0102): patterns, connections, deadlines, automations.

None of them asks a model: each is made in code from records Enzo keeps or reads.
"""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx2
import pytest
from fastapi import FastAPI
from sqlalchemy import update
from sqlalchemy.ext.asyncio import async_sessionmaker

from enzo.agent.loop import TurnOutcome
from enzo.agent.service import ConversationService
from enzo.brain import Message, ToolCall, ToolResult
from enzo.brain.router import Router
from enzo.config import Settings
from enzo.connectors.mcp import McpResult
from enzo.gateway.app import create_app
from enzo.home import connect
from enzo.home.deadlines import MAX_CARDS, Deadlines
from enzo.home.patterns import routine, schedule_text
from enzo.hooks.sources import PollError, Sources
from enzo.ideas import Ideas
from enzo.store.repository import Store
from enzo.store.schema import HookRow, MessageRow
from enzo.tools.registry import ToolOutcome
from tests.agent import tools as t
from tests.gateway.test_api import config
from tests.gateway.test_feed import Rig
from tests.gateway.test_home import client_of, home
from tests.subagents.fakes import close_all

UTC_ZONE = ZoneInfo("UTC")


@pytest.fixture
async def rig(store: Store, tmp_path: Path) -> AsyncIterator[Rig]:
    made = Rig(store, tmp_path / "config")
    made.helpers.service.ideas = Ideas(store.engine)
    try:
        yield made
    finally:
        await close_all()


def at(day: int, hour: int = 9, minute: int = 0) -> datetime:
    """December 2026: the 7th is a Monday."""
    return datetime(2026, 12, day, hour, minute, tzinfo=UTC)


# 1. Pattern cards


def test_a_routine_is_three_asks_on_one_weekday_or_near_one_time_of_day() -> None:
    mondays = [at(7, 8), at(14, 17), at(21, 12)]  # the times differ: the day is the rhythm
    assert routine(mondays, UTC_ZONE) == {"weekday": "Monday"}

    mornings = [at(8, 9, 0), at(10, 9, 40), at(16, 8, 15)]  # three different days
    assert routine(mornings, UTC_ZONE) == {"time": "09:00"}

    assert routine([at(7), at(14)], UTC_ZONE) is None  # two are not a rhythm
    scattered = [at(8, 6), at(10, 13), at(16, 21)]
    assert routine(scattered, UTC_ZONE) is None
    # One evening is one day, however often they asked: "every Monday" came from a single evening.
    evening = [at(7, 20, 0), at(7, 20, 5), at(7, 20, 9)]
    assert routine(evening, UTC_ZONE) is None
    assert routine([*evening, at(14, 9)], UTC_ZONE) is None
    # The weekday is the user's, not UTC's: late Sunday in UTC is Monday in Auckland.
    late = [at(6, 20), at(13, 20), at(20, 20)]
    assert routine(late, ZoneInfo("Pacific/Auckland")) == {"weekday": "Monday"}


def test_the_chat_words_come_with_the_routine() -> None:
    assert schedule_text("sales numbers", {"weekday": "Monday"}) == (
        "Every Monday at 09:00: sales numbers"
    )
    assert schedule_text("sales numbers", {"time": "08:15"}) == "Every day at 08:15: sales numbers"
    assert schedule_text("sales numbers", None) is None


async def user_ask(store: Store, text: str, when: datetime) -> None:
    chat = await store.create_conversation(title="asks")
    await store.save_turn(
        chat, messages=[Message.user(text), Message.assistant("done")], origin="user"
    )
    async with async_sessionmaker(store.engine).begin() as session:
        await session.execute(
            update(MessageRow)
            .where(MessageRow.conversation_id == chat, MessageRow.role == "user")
            .values(created_at=when)
        )


async def test_a_coach_idea_is_a_pattern_card_with_its_routine(rig: Rig, store: Store) -> None:
    now = datetime.now(UTC).replace(hour=9, minute=0, second=0, microsecond=0)
    monday = now - timedelta(days=now.weekday())
    ask = "summarize the zorblequux sales numbers"
    for week in range(3):
        await user_ask(store, ask, monday - timedelta(days=7 * week))
    ideas = rig.helpers.service.ideas
    assert ideas is not None
    await ideas.add("Make a playbook for it", "enzo", why="You asked 3 times.", ask=ask)
    await ideas.add("Back up the photos", "enzo", why="The disk is full.")
    scattered = "plan the wibblefrotz offsite"
    for day, hour in ((1, 6), (3, 13), (5, 21)):  # no weekday or time repeats
        await user_ask(store, scattered, (now - timedelta(days=day)).replace(hour=hour))
    await ideas.add(
        "Make a playbook for the offsite", "enzo", why="You asked 3 times.", ask=scattered
    )

    async with rig.client() as c:
        body = await home(c, timezone="UTC")

    by_text = {s["text"]: s for s in body["suggestions"]}
    card = by_text["Make a playbook for it"]
    assert (card["kind"], card["ask"], card["routine"]) == (
        "pattern",
        ask,
        {"weekday": "Monday", "time": None},
    )
    assert card["schedule_text"] == f"Every Monday at 09:00: {ask}"
    assert [(p["text"], p["strong"]) for p in card["parts"]] == [
        ("You ask for ", False),
        (ask, True),
        (" on ", False),
        ("Mondays", True),
    ]
    plain = by_text["Make a playbook for the offsite"]
    assert (plain["kind"], plain["routine"], plain["schedule_text"]) == ("pattern", None, None)
    assert [p["strong"] for p in plain["parts"]] == [False, True]  # offers only the playbook
    other = by_text["Back up the photos"]
    assert (other["kind"], other["ask"], other["parts"]) == ("idea", None, [])


# 2. Connection cards


class Accounts:
    def __init__(self) -> None:
        self.on: set[str] = set()

    def connected(self, provider: str) -> bool:
        return provider in self.on


def app_with(store: Store, tmp_path: Path, accounts: Accounts, *, models: bool = True) -> FastAPI:
    router = Router(config(), build=lambda _c: None, available=lambda _c: models)  # type: ignore[arg-type,return-value]
    return create_app(
        Settings(env="test", config_dir=tmp_path / "config"),
        service=ConversationService(store, router, t.registry()),
        accounts=accounts,  # type: ignore[arg-type]
    )


def refused(tool: str, content: str) -> TurnOutcome:
    call = ToolCall(id="c1", name=tool, arguments_json="{}")
    result = ToolResult(call_id="c1", name=tool, content=content, is_error=True)
    done = ToolOutcome(call=call, result=result, status="failed", latency_ms=1.0)
    return TurnOutcome(stop="final_answer", text="", messages=(), steps=1, tool_outcomes=(done,))


async def test_a_tool_that_needed_a_sign_in_is_a_connection_card_until_it_is_dismissed(
    store: Store, tmp_path: Path
) -> None:
    accounts = Accounts()
    app = app_with(store, tmp_path, accounts)
    notes = connect.ConnectNotes(tmp_path / "config")
    async with client_of(app) as c:
        assert (await home(c))["setup"][
            "connect"
        ] == []  # nothing was asked yet; the first-run step
        assert (await c.post("/setup/done")).status_code == 200  # is the only card at first
        assert (await home(c))["setup"] is None

        notes(
            uuid.uuid4(),
            "what is on my calendar",
            "user",
            refused("calendar_list_events", "Google is not connected: /login google read"),
        )
        notes(
            uuid.uuid4(), "my pull requests", "user", refused("github_search", "run /login github")
        )
        (setup,) = [(await home(c))["setup"]]
        assert setup["step"] is None
        assert [(x["service"], x["text"], x["settings_section"]) for x in setup["connect"]] == [
            ("google", "Connect Google so Enzo can see your calendar.", "accounts"),
            ("github", "Connect GitHub so Enzo can work with your GitHub.", "accounts"),
        ]

        # Dismissed: gone, and it stays gone for 30 days even when it is needed again.
        assert (await c.post("/home/connect/google/dismiss")).status_code == 204
        notes(uuid.uuid4(), "again", "user", refused("gmail_search_threads", "/login google"))
        assert [x["service"] for x in (await home(c))["setup"]["connect"]] == ["github"]
        assert (await c.post("/home/connect/nope/dismiss")).status_code == 404

        # Connected: the card goes.
        accounts.on.add("github")
        assert (await home(c))["setup"] is None
    saved = json.loads((tmp_path / "config" / "home.json").read_text())
    assert set(saved["connect"]) == {"google", "github"}
    assert "token" not in json.dumps(saved)


async def test_a_dismissed_connection_card_comes_back_after_30_days_only_when_needed_again(
    tmp_path: Path,
) -> None:
    now = datetime.now(UTC)
    connect.record(tmp_path, "google", "read your email", now - timedelta(days=40))
    connect.dismiss(tmp_path, "google", now - timedelta(days=35))
    assert connect.pending(tmp_path, now) == []  # asked before the dismissal: not again
    connect.record(tmp_path, "google", "read your email", now - timedelta(days=1))
    assert connect.pending(tmp_path, now) == [("google", "read your email")]
    connect.dismiss(tmp_path, "google", now - timedelta(days=5))
    assert connect.pending(tmp_path, now) == []


async def test_a_watch_or_brief_read_with_no_connected_tool_is_recorded(
    store: Store, tmp_path: Path
) -> None:
    folder = tmp_path / "config"
    sources = Sources(
        http=httpx2.AsyncClient(),
        tools=lambda _name: None,
        on_missing=lambda label: connect.missing_read(folder, label),
    )
    with pytest.raises(PollError):
        await sources.call("gmail_search_threads", {}, "Gmail")
    with pytest.raises(PollError):
        await sources.call("calendar_list_events", {}, "Google Calendar")
    assert connect.pending(folder) == [("google", "see your calendar")]  # the latest reason

    accounts = Accounts()
    async with client_of(app_with(store, tmp_path, accounts)) as c:
        await c.post("/setup/done")
        (card,) = (await home(c))["setup"]["connect"]
        assert card["text"] == "Connect Google so Enzo can see your calendar."
        accounts.on.add("google")
        assert (await home(c))["setup"] is None


async def test_a_missing_model_account_is_a_connection_card(store: Store, tmp_path: Path) -> None:
    folder = tmp_path / "config"
    outcome = TurnOutcome(
        stop="brain_failure", text="", messages=(), steps=0, failure="not_connected"
    )
    connect.ConnectNotes(folder)(uuid.uuid4(), "hi", "user", outcome)
    async with client_of(app_with(store, tmp_path, Accounts(), models=False)) as c:
        setup = (await home(c))["setup"]
    assert setup["step"] == "model"
    assert setup["connect"] == []  # the first-run step already says so
    async with client_of(app_with(store, tmp_path, Accounts(), models=True)) as c:
        assert (await home(c))["setup"]["step"] == "google"  # models are there: no model card


# 3. Deadline cards


def mail(ident: str, subject: str, sender: str, when: datetime) -> dict[str, Any]:
    return {
        "id": ident,
        "messages": [
            {"id": f"m-{ident}", "subject": subject, "sender": sender, "date": when.isoformat()}
        ],
    }


class Mailbox:
    """A read-only Gmail double: answers each search by its words and records every call."""

    def __init__(self, found: dict[str, list[dict[str, Any]]] | Exception) -> None:
        self.found = found
        self.calls: list[tuple[str, dict[str, Any], str]] = []
        self.delay = 0.0
        #: When set, every read waits for it: a Gmail that has not answered yet.
        self.gate: asyncio.Event | None = None

    async def call(self, name: str, args: dict[str, Any], service: str) -> McpResult:
        self.calls.append((name, args, service))
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.gate is not None:
            await self.gate.wait()
        if isinstance(self.found, Exception):
            raise self.found
        query = str(args["query"])
        threads = next((v for k, v in self.found.items() if k in query), [])
        return McpResult(text="in the structured data", data={"threads": threads})


def with_deadlines(rig: Rig, reader: Mailbox) -> tuple[FastAPI, Deadlines]:
    app = create_app(
        Settings(env="test", config_dir=rig.config_dir),
        service=rig.helpers.service,
        background=rig.background,
    )
    app.state.deadlines = deadlines = Deadlines(reader)
    return app, deadlines


def deadline_cards(body: dict[str, Any]) -> list[dict[str, Any]]:
    return [n for n in body["needs_you"] if n["kind"] == "deadline"]


async def test_deadline_cards_read_mail_only_and_are_cleaned_capped_and_one_per_thread(
    rig: Rig,
) -> None:
    now = datetime.now(UTC)
    renewal = mail(
        "a1",
        "Your [plan](https://evil.example) <b>renews</b> soon",
        "Cloud <hi@cloud.example>",
        now,
    )
    found = {
        "payment due": [
            renewal,
            mail("b2", "Invoice 77 due", "Billing <pay@shop.example>", now - timedelta(hours=1)),
        ],
        "renewal": [renewal],  # the same thread in two searches: one card
        "flight": [
            mail(f"f{n}", f"Flight {n}", "Air <air@air.example>", now - timedelta(days=n))
            for n in range(1, 5)
        ],
        "rsvp": [
            mail("../etc", "Bad id", "x@example.com", now),
            mail("r9", "Dinner?", "Sam <sam@example.com>", now - timedelta(days=6)),
        ],
    }
    reader = Mailbox(found)
    app, _ = with_deadlines(rig, reader)
    async with client_of(app) as c:
        cards = deadline_cards(await home(c))

        assert len(cards) == MAX_CARDS  # 8 threads found, 5 shown, newest first
        assert [d["deadline"]["key"] for d in cards] == [
            "deadline:a1", "deadline:b2", "deadline:f1", "deadline:f2", "deadline:f3"
        ]  # fmt: skip
        first = cards[0]
        assert (
            first["deadline"]["subject"] == "Your (plan)(https://evil.example) (b)renews(/b) soon"
        )
        assert first["deadline"]["sender"] == "Cloud"
        assert first["text"] == "“Your (plan)(https://evil.example) (b)renews(/b) soon” from Cloud"
        assert first["opens"] == {
            "kind": "url", "url": "https://mail.google.com/mail/#all/a1",
            "conversation_id": None, "approval_id": None, "watch_id": None,
        }  # fmt: skip
        assert first["deadline"]["kind"] == "bill"  # the first search that found it

        # Read-only: only searches, through Gmail, from the last week, with no promotions.
        assert {name for name, _, _ in reader.calls} == {"gmail_search_threads"}
        assert {service for _, _, service in reader.calls} == {"Gmail"}
        assert all(
            "newer_than:7d" in a["query"]
            and "-category:promotions" in a["query"]
            and "-category:social" in a["query"]
            for _, a, _ in reader.calls
        )

        # Read again only after 3 hours: the second look is the cache.
        before = len(reader.calls)
        assert len(deadline_cards(await home(c))) == MAX_CARDS
        assert len(reader.calls) == before

        # Dismissed per thread, with the same store as the happened cards.
        assert (await c.post("/home/happened/deadline:a1/dismiss")).status_code == 204
        assert "deadline:a1" not in [d["deadline"]["key"] for d in deadline_cards(await home(c))]


async def test_a_slow_gmail_never_holds_home_up_and_the_cards_come_when_it_answers(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    reader = Mailbox(
        {"payment due": [mail("a1", "Invoice", "Bob <b@example.com>", datetime.now(UTC))]}
    )
    reader.gate = asyncio.Event()  # Gmail does not answer until the gate opens
    app, deadlines = with_deadlines(rig, reader)
    monkeypatch.setattr("enzo.gateway.home.BRIEF_WAIT_S", 0.05)
    async with client_of(app) as c:
        # Home answers while Gmail has not: no clock bound, so a slow runner can't fail it.
        assert deadline_cards(await asyncio.wait_for(home(c), timeout=30)) == []
        assert reader.calls  # the read did start
        reader.gate.set()
        await deadlines.refresh()  # the background read finishes
        assert [d["deadline"]["key"] for d in deadline_cards(await home(c))] == ["deadline:a1"]


async def test_no_gmail_or_a_read_error_means_no_cards_and_no_error(rig: Rig) -> None:
    for failure in (PollError("Gmail is not connected"), RuntimeError("boom")):
        app, _ = with_deadlines(rig, Mailbox(failure))
        async with client_of(app) as c:
            body = await home(c)
        assert deadline_cards(body) == []
    # Not connected is asked again next time (it may be connected by then).
    reader = Mailbox(PollError("Gmail is not connected"))
    _, deadlines = with_deadlines(rig, reader)
    await deadlines.current(1.0)
    assert deadlines.stale()


# 5. The Automations panel


async def test_the_automations_panel_lists_a_task_and_a_watch_with_their_ids(rig: Rig) -> None:
    task = await rig.schedule.schedule_task(
        "file my hours",
        at=datetime.now(UTC) + timedelta(days=1),
        timezone="UTC",
        repeat="weekly",
        max_runs=10,
    )
    reminder = await rig.schedule.remind(
        "stand up", at=datetime.now(UTC) + timedelta(hours=1), timezone="UTC"
    )
    async with rig.sessions.begin() as session:
        hook = HookRow(
            what="the price of the kettle",
            source="page",
            target={"kind": "page", "url": "https://shop.example.com/kettle"},
            scope="page:kettle",
            rule="changes",
            instruction="tell me",
            interval_s=900,
            max_wakes=1,
            timezone="UTC",
        )
        session.add(hook)
        await session.flush()
        watch_id = hook.id
    async with rig.client() as c:
        panel = next(p for p in (await home(c))["panels"] if p["key"] == "automations")
        assert [(i["kind"], i["id"]) for i in panel["items"]] == [
            ("task", task.id),
            ("watch", watch_id),
        ]  # a reminder that does not repeat is not an automation
        assert reminder.id not in [i["id"] for i in panel["items"] if i["kind"] == "task"]
        assert panel["items"][0]["text"].endswith("· file my hours")
        assert panel["items"][0]["next"] is not None
        assert panel["items"][1]["text"] == "Watch: the price of the kettle"
        rows = panel["blocks"][0]["rows"]
        assert [r["title"] for r in rows] == [i["text"] for i in panel["items"]]

        # Cancelling goes through the endpoints that exist.
        assert (await c.delete(f"/scheduled/{task.id}")).status_code == 204
        assert (await c.delete(f"/watches/{watch_id}")).status_code == 204
        after = next(p for p in (await home(c))["panels"] if p["key"] == "automations")
        assert (after["items"], after["blocks"]) == ([], [])

        # Hidden like the other built-in panels.
        assert (await c.post("/home/panels/automations/hide")).status_code == 204
        hidden = next(p for p in (await home(c))["panels"] if p["key"] == "automations")
        assert (hidden["hidden"], hidden["items"], hidden["blocks"]) == (True, None, [])
