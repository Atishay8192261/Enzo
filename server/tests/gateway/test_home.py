"""``GET /home``: the bands Home draws, in one response (ADR 0101)."""

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx2
import pytest
from fastapi import FastAPI
from sqlalchemy import update

from enzo.agent.service import ConversationService
from enzo.brain.router import Router
from enzo.brief import Briefs
from enzo.config import Settings
from enzo.gateway.app import create_app
from enzo.goals import Goals
from enzo.home.state import arranged, read_layout, save
from enzo.ideas import Ideas
from enzo.library import Library
from enzo.panels.blocks import validate_blocks
from enzo.schedule import Background
from enzo.store.repository import Store
from enzo.store.schema import HookRow, JobRow, LibraryItemRow
from tests.agent import tools as t
from tests.gateway.test_api import config
from tests.gateway.test_feed import Rig, at, open_card
from tests.subagents.fakes import close_all


@pytest.fixture
async def rig(store: Store, tmp_path: Path) -> AsyncIterator[Rig]:
    made = Rig(store, tmp_path / "config")
    service = made.helpers.service
    service.ideas = Ideas(store.engine)
    service.goals = Goals(store.engine, tmp_path / "enzo", made.schedule)
    (tmp_path / "enzo").mkdir()
    service.library = Library(store.engine, tmp_path / "enzo")
    try:
        yield made
    finally:
        await close_all()


def client_of(app: FastAPI) -> httpx2.AsyncClient:
    return httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url="http://enzo")


async def home(c: httpx2.AsyncClient, **params: Any) -> dict[str, Any]:
    r = await c.get("/home", params=params)
    assert r.status_code == 200, r.text
    found: dict[str, Any] = r.json()
    return found


async def test_an_empty_home_has_no_bands_and_the_built_in_panels(rig: Rig) -> None:
    async with rig.client() as c:
        body = await home(c)

    assert body["setup"] is None
    assert (body["needs_you"], body["today"], body["happened"], body["suggestions"]) == (
        [],
        None,
        [],
        [],
    )
    assert [(p["key"], p["builtin"], p["blocks"], p["hidden"]) for p in body["panels"]] == [
        ("weather", True, [], False),
        ("calendar", True, [], False),
        ("inbox", True, [], False),
        ("goals", True, [], False),
        ("ideas", True, [], False),
        ("saved", True, [], False),
        ("automations", True, [], False),
    ]


async def test_setup_asks_for_a_model_account_first_then_google(
    store: Store, tmp_path: Path
) -> None:
    class Accounts:
        def connected(self, _provider: str) -> bool:
            return False

    def client(*, models: bool, demo: bool = False) -> httpx2.AsyncClient:
        router = Router(config(), build=lambda _c: None, available=lambda _c: models)  # type: ignore[arg-type,return-value]
        service = ConversationService(store, router, t.registry())
        app = create_app(
            Settings(env="test", config_dir=tmp_path / "config", demo=demo),
            service=service,
            accounts=Accounts(),  # type: ignore[arg-type]
        )
        return httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url="http://enzo")

    async with client(models=False) as c:
        assert (await home(c))["setup"]["step"] == "model"
    async with client(models=True) as c:
        assert (await home(c))["setup"]["step"] == "google"
    async with client(models=True, demo=True) as c:
        # The hosted demo has no Google sign-in, so it never asks for one.
        assert (await home(c))["setup"] is None
    async with client(models=True) as c:
        # Finishing the guided setup ends the card: Google stays optional.
        assert (await c.post("/setup/done")).status_code == 200
        assert (await home(c))["setup"] is None


async def test_needs_you_holds_open_approvals_and_watches_waiting_for_their_yes(rig: Rig) -> None:
    bills = await rig.chat("Bills")
    answered = await rig.chat("Old")
    await open_card(rig.store, bills, "a1")
    await open_card(rig.store, answered, "a2")
    await rig.store.decide(answered, "a2", approved=True)
    async with rig.sessions.begin() as session:
        session.add(
            HookRow(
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
        )

    async with rig.client() as c:
        needs = (await home(c))["needs_you"]
        assert [(n["kind"], n["opens"]["kind"]) for n in needs] == [
            ("approval", "chat"),
            ("watch", "watch"),
        ]
        approval, watch = needs
        assert approval["opens"]["conversation_id"] == str(bills)
        assert approval["opens"]["approval_id"] == "a1"
        assert approval["text"] == "Enzo is waiting for your approval."  # no tool name
        assert watch["text"] == "Turn on the watch: the price of the kettle"
        # The card is answered: it leaves Needs you.
        await rig.store.decide(bills, "a1", approved=False)
        assert [n["kind"] for n in (await home(c))["needs_you"]] == ["watch"]


async def test_reply_drafts_are_one_item_until_they_are_a_day_old(rig: Rig) -> None:
    from enzo.brief.drafts import DraftReplies  # noqa: PLC0415 - only this test builds one

    now = datetime.now(UTC)
    folder = rig.config_dir
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "brief.json").write_text(
        json.dumps(
            {
                "drafts": True,
                "drafted": [
                    {
                        "id": "m1",
                        "at": now.isoformat(),
                        "to": "sam@example.com",
                        "subject": "Re: a",
                    },
                    {
                        "id": "m2",
                        "at": now.isoformat(),
                        "to": "kim@example.com",
                        "subject": "Re: b",
                    },
                    {
                        "id": "m3",
                        "at": (now - timedelta(days=2)).isoformat(),
                        "to": "old@example.com",
                        "subject": "Re: c",
                    },
                ],
            }
        )
    )
    app = create_app(
        Settings(env="test", config_dir=folder),
        service=rig.helpers.service,
        background=rig.background,
    )
    app.state.drafts = DraftReplies(folder, lambda _name: None)
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url="http://e"
    ) as c:
        (item,) = (await home(c))["needs_you"]

    assert (item["kind"], item["text"]) == ("drafts", "2 reply drafts Enzo wrote")


async def test_today_is_the_brief_and_a_slow_one_does_not_hold_home_up(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Composed:
        headline, text = "Fri 5 Dec: 2 events.", "Fri 5 Dec: 2 events.\n\nCalendar today"

    class Fake:
        wait = False

        async def compose(self, _timezone: str) -> Composed:
            if self.wait:
                await asyncio.sleep(60)
            return Composed()

    fake = Fake()
    briefs = Briefs.__new__(Briefs)
    briefs.brief = fake  # type: ignore[assignment]
    background = Background(rig.schedule, rig.background.bus, rig.background.runner, briefs=briefs)
    app = create_app(
        Settings(env="test", config_dir=rig.config_dir),
        service=rig.helpers.service,
        background=background,
    )
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url="http://e"
    ) as c:
        assert (await home(c, timezone="Europe/Paris"))["today"] == {
            "headline": "Fri 5 Dec: 2 events.",
            "text": "Fri 5 Dec: 2 events.\n\nCalendar today",
        }
        monkeypatch.setattr("enzo.gateway.home.BRIEF_WAIT_S", 0.05)
        fake.wait = True
        assert (await home(c))["today"] is None  # Google is slow: Home goes on without it


async def test_happened_is_new_items_with_running_work_first_and_each_can_be_dismissed(
    rig: Rig,
) -> None:
    chat = await rig.chat("Groceries")
    rig.config_dir.mkdir(parents=True)
    (rig.config_dir / "feed.json").write_text(json.dumps({"seen_at": at(10).isoformat()}))
    await rig.run(chat, "reminder", "Before", "delivered", 1)
    await rig.run(chat, "reminder", "Call mom", "delivered", 20)
    await rig.run(chat, "task", "Fares fell.", "reported", 21)
    # A helper at work, and a task whose run is going now.
    await rig.helper(chat, "started", "A helper started: Research")
    async with rig.sessions.begin() as session:
        await session.execute(
            update(JobRow)
            .where(JobRow.text == "task Fares fell.")
            .values(running_since=datetime.now(UTC), conversation_id=chat)
        )
    async with rig.client() as c:
        happened = (await home(c))["happened"]
        assert [(h["kind"], h["running"], h["text"]) for h in happened] == [
            ("helper", True, "Research"),
            ("task", True, "task Fares fell."),
            ("task", False, "Fares fell."),
            ("reminder", False, "Call mom"),
        ]
        assert happened[0]["chat_title"] == "Groceries"

        # Dismissing a card removes it, and only it; it stays gone after a reload.
        key = happened[3]["key"]
        assert (await c.post(f"/home/happened/{key}/dismiss")).status_code == 204
        assert (await c.post(f"/home/happened/{key}/dismiss")).status_code == 204  # twice: fine
        after = (await home(c))["happened"]
        assert [h["text"] for h in after] == ["Research", "task Fares fell.", "Fares fell."]
        assert json.loads((rig.config_dir / "home.json").read_text())["dismissed"] == [key]

        # Seen (the feed's own mark) takes the finished ones off; work still running stays.
        newest = max(h["at"] for h in after if not h["running"])
        assert (await c.post("/feed/seen", json={"until": newest})).status_code == 200
        assert [h["running"] for h in (await home(c))["happened"]] == [True, True]


async def test_an_open_card_is_in_needs_you_not_in_happened(rig: Rig) -> None:
    chat = await rig.chat("Bills")
    async with rig.client() as c:
        await home(c)  # the first look sets the mark
        await asyncio.sleep(0.01)
        await rig.run(chat, "task", "", "needs_approval", 100)
        await open_card(rig.store, chat)
        body = await home(c)
    assert [n["kind"] for n in body["needs_you"]] == ["approval"]
    assert body["happened"] == []


async def test_suggestions_are_enzos_open_ideas_and_the_ideas_panel_holds_the_users(
    rig: Rig,
) -> None:
    ideas = rig.helpers.service.ideas
    assert ideas is not None
    await ideas.add("Learn the cello", "user")
    theirs = await ideas.add("Back up the photos", "enzo", why="The disk is 95% full.")
    dismissed = await ideas.add("Buy a plant", "enzo", why="You asked twice.")
    await ideas.close(dismissed.id, "dismissed")
    async with rig.client() as c:
        body = await home(c)

    assert [(i["id"], i["why"], i["source"]) for i in body["suggestions"]] == [
        (theirs.id, "The disk is 95% full.", "enzo")
    ]
    panel = next(p for p in body["panels"] if p["key"] == "ideas")
    assert panel["blocks"] == [
        {"type": "list", "rows": [{"title": "Learn the cello", "detail": "", "value": ""}]}
    ]


async def test_goals_and_saved_panels_come_from_enzos_records(rig: Rig, tmp_path: Path) -> None:
    service = rig.helpers.service
    assert service.goals is not None
    assert service.library is not None
    goal = await service.goals.create("Renew my passport", steps=["Photos", "Form", "Mail"])
    await service.goals.progress(
        goal.id, done=[1], evidence="The user said the photos are done.", basis="user_confirmed"
    )
    for n in range(7):
        (tmp_path / "enzo" / f"note-{n}.md").write_text(f"# Note {n}\n\ntext {n}\n")
        await service.library.keep(f"note-{n}.md", origin="marked")
    async with rig.client() as c:
        panels = {p["key"]: p for p in (await home(c))["panels"]}

    assert panels["goals"]["blocks"] == [
        {"type": "progress", "label": "Renew my passport", "value": 1.0, "max": 3.0}
    ]
    rows = panels["saved"]["blocks"][0]["rows"]
    assert len(rows) == 5  # the last five kept
    assert rows[0]["title"] == "Note 6"
    for p in panels.values():
        if p["blocks"]:  # a panel with nothing yet is drawn empty
            validate_blocks(p["blocks"])  # the same blocks a user panel holds


async def test_saved_shows_the_users_own_day_and_plain_words(rig: Rig, tmp_path: Path) -> None:
    """Kept in the evening in California, when UTC is a day ahead: shown as that evening's day."""
    service = rig.helpers.service
    assert service.library is not None
    (tmp_path / "enzo" / "moon.html").write_text("<title>The Moon</title>")
    item = await service.library.keep("moon.html", origin="marked")
    evening = datetime(2026, 12, 23, 0, 40, tzinfo=UTC)  # 22 December, 16:40 in Los Angeles
    async with service.store.engine.begin() as db:
        await db.execute(
            update(LibraryItemRow).where(LibraryItemRow.id == item.id).values(updated_at=evening)
        )
    async with rig.client() as c:
        body = (await c.get("/home", params={"timezone": "America/Los_Angeles"})).json()
    row = next(p for p in body["panels"] if p["key"] == "saved")["blocks"][0]["rows"][0]
    assert (row["detail"], row["value"]) == ("web page", "22 Dec")


async def test_a_built_in_panel_can_be_hidden_and_shown_again(rig: Rig) -> None:
    async with rig.client() as c:
        assert (await c.post("/home/panels/goals/hide")).status_code == 204
        assert (await c.post("/home/panels/goals/hide")).status_code == 204
        panels = {p["key"]: p["hidden"] for p in (await home(c))["panels"]}
        assert panels == {
            "weather": False,
            "calendar": False,
            "inbox": False,
            "goals": True,
            "ideas": False,
            "saved": False,
            "automations": False,
        }
        assert (await c.post("/home/panels/goals/show")).status_code == 204
        assert {p["hidden"] for p in (await home(c))["panels"]} == {False}
        assert (await c.post("/home/panels/nope/hide")).status_code == 404
    assert json.loads((rig.config_dir / "home.json").read_text())["hidden"] == []


async def test_the_user_arranges_the_panels_and_home_keeps_their_order_and_sizes(
    rig: Rig,
) -> None:
    async with rig.client() as c:
        r = await c.put(
            "/home/layout", json={"order": ["saved", "goals", "gone"], "wide": ["goals", "nope"]}
        )
        assert r.status_code == 204
        panels = (await home(c))["panels"]
        # Their order first, then the rest in Home's own order; a key no panel has changes
        # nothing, and a wide key outside the order is dropped.
        assert [(p["key"], p["wide"]) for p in panels] == [
            ("saved", False),
            ("goals", True),
            ("weather", False),
            ("calendar", False),
            ("inbox", False),
            ("ideas", False),
            ("automations", False),
        ]
        kept = json.loads((rig.config_dir / "home.json").read_text())["layout"]
        assert kept == {"order": ["saved", "goals", "gone"], "wide": ["goals"]}


@pytest.mark.parametrize(
    "body",
    [
        {"order": [""]},
        {"order": ["x" * 201]},
        {"order": [f"p{i}" for i in range(201)]},
        {"order": ["goals"], "wide": ["goals"], "extra": 1},
        {"wide": ["goals"]},
    ],
)
async def test_a_layout_out_of_bounds_is_refused(rig: Rig, body: dict[str, Any]) -> None:
    async with rig.client() as c:
        assert (await c.put("/home/layout", json=body)).status_code == 422
    assert not (rig.config_dir / "home.json").exists()


def test_a_layout_that_cannot_be_read_is_home_s_own_order(tmp_path: Path) -> None:
    for layout in ["nope", {"order": "goals"}, {"order": [1, "goals", "goals"], "wide": [2]}]:
        save(tmp_path, {"layout": layout})
        order, wide = read_layout(tmp_path)
        assert order in ([], ["goals"])
        assert wide == set()
    assert arranged(["a", "b", "c"], str, ["c", "x", "a"]) == ["c", "a", "b"]


async def test_home_needs_the_token_and_keeps_no_secret(rig: Rig) -> None:
    async with rig.client(token="t0ken-for-tests") as c:
        assert (await c.get("/home")).status_code == 401
        assert (await c.post("/home/happened/x/dismiss")).status_code == 401
        assert (await c.post("/home/panels/goals/hide")).status_code == 401
    assert not (rig.config_dir / "home.json").exists()
