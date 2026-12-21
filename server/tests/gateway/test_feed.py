"""``/feed``: what Enzo did on its own, across every chat, newest first, with what is new since
the user last looked (spec §10.1)."""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx2
import pytest
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import async_sessionmaker

from enzo.agent.approvals import ApprovalRequest
from enzo.brain.models import Message, ToolCall
from enzo.config import Settings
from enzo.gateway.app import create_app
from enzo.hooks.sources import Sources
from enzo.hooks.store import Hooks
from enzo.hooks.watcher import Watcher
from enzo.schedule import Background, Bus, Runner, Schedule
from enzo.store.repository import Store
from enzo.store.schema import HookEventRow, HookRow, JobRow, JobRunRow
from enzo.workflows.store import NewStep
from tests.subagents.fakes import close_all
from tests.workflows.fakes import CATALOG, flows

START = datetime.now(UTC) - timedelta(hours=1)


def at(minutes: int) -> datetime:
    return START + timedelta(minutes=minutes)


class Rig:
    def __init__(self, store: Store, config_dir: Path) -> None:
        self.store = store
        made = flows(store, {})
        self.helpers, self.workflows = made.rig.helpers, made.flows
        self.schedule = Schedule(store.engine)
        bus = Bus()
        never = Sources(http=httpx2.AsyncClient(), tools=lambda _name: None)  # nothing is read
        watcher = Watcher(Hooks(store.engine), never, bus)
        self.background = Background(self.schedule, bus, Runner(self.schedule, bus), watcher)
        self.config_dir = config_dir
        self.sessions = async_sessionmaker(store.engine)

    def client(self, token: str | None = None) -> httpx2.AsyncClient:
        cfg = Settings(
            env="test",
            config_dir=self.config_dir,
            api_token=SecretStr(token) if token else None,
        )
        app = create_app(
            cfg,
            service=self.helpers.service,
            background=self.background,
            helpers=self.helpers,
            workflows=self.workflows,
        )
        return httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url="http://enzo")

    async def chat(self, title: str | None) -> uuid.UUID:
        return await self.store.create_conversation("main", title)

    async def run(self, chat: uuid.UUID, kind: str, text: str, outcome: str, when: int) -> None:
        """A reminder delivered, or a task's run reported, in ``chat``."""
        async with self.sessions.begin() as session:
            job = JobRow(kind=kind, text=f"{kind} {text}", timezone="UTC", first_at=at(when))
            session.add(job)
            await session.flush()
            session.add(
                JobRunRow(
                    job_id=job.id,
                    conversation_id=chat,
                    text=text,
                    due_at=at(when),
                    delivered_at=at(when),
                    late=False,
                    after=0,
                    outcome=outcome,
                )
            )

    async def watch(self, chat: uuid.UUID, text: str, outcome: str, when: int) -> None:
        async with self.sessions.begin() as session:
            hook = HookRow(
                what="the price",
                source="page",
                target={},
                scope="page:x",
                rule="changes",
                instruction="tell me",
                interval_s=60,
                max_wakes=1,
                timezone="UTC",
            )
            session.add(hook)
            await session.flush()
            session.add(
                HookEventRow(
                    hook_id=hook.id,
                    kind="wake",
                    detected_at=at(when),
                    state="done",
                    outcome=outcome,
                    text=text,
                    conversation_id=chat,
                    position=0,
                    delivered_at=at(when),
                )
            )

    async def helper(self, chat: uuid.UUID, kind: Any, text: str) -> None:
        own = await self.chat(None)
        made = await self.helpers.store.add(
            parent_id=chat,
            root_id=chat,
            chat_id=own,
            coordinator_id=None,
            depth=1,
            title="Research",
            brief="look",
            request=None,
            turn_id=None,
        )
        await self.helpers.store.notice(made, kind, text)

    async def workflow(self, chat: uuid.UUID, kind: Any, text: str) -> None:
        store = self.workflows.store
        made = await store.add(
            CATALOG[0], {}, [], conversation_id=chat, started_by="user", turn_id=None
        )
        await store.notice(made, kind, text)


@pytest.fixture
async def feed(store: Store, tmp_path: Path) -> AsyncIterator[Rig]:
    made = Rig(store, tmp_path / "config")
    try:
        yield made
    finally:
        await close_all()


async def get(c: httpx2.AsyncClient, **params: Any) -> dict[str, Any]:
    r = await c.get("/feed", params=params)
    assert r.status_code == 200, r.text
    found: dict[str, Any] = r.json()
    return found


async def test_the_feed_gathers_what_enzo_did_in_every_chat_newest_first(feed: Rig) -> None:
    home = await feed.chat("Groceries")
    other = await feed.chat("Trip to Lisbon")
    gone = await feed.chat("Old chat")
    await feed.run(home, "reminder", "Buy milk", "delivered", 1)
    await feed.run(home, "task", "nothing yet", "quiet", 2)  # a quiet run says nothing
    await feed.run(other, "task", "Fares dropped to $412.", "reported", 3)
    await feed.run(other, "task", "", "needs_approval", 4)
    await feed.watch(home, "The price fell to $9.", "reported", 5)
    await feed.helper(other, "started", "A helper started: Research")  # the user asked for it
    await feed.helper(other, "done", "A helper finished: Research")
    await feed.workflow(home, "resumed", "Compare goes on")
    await feed.workflow(home, "done", "Compare finished")
    await feed.run(gone, "reminder", "In the trash", "delivered", 6)
    await feed.store.move_to_trash(gone)  # its items go with it

    async with feed.client() as c:
        items = (await get(c))["items"]

    assert [(i["kind"], i["outcome"], i["text"]) for i in items] == [
        ("workflow", "done", "Compare finished"),
        ("helper", "done", "A helper finished: Research"),
        ("watch", "reported", "The price fell to $9."),
        ("task", "needs_approval", ""),
        ("task", "reported", "Fares dropped to $412."),
        ("reminder", "delivered", "Buy milk"),
    ]
    titles = {i["text"]: (i["chat_title"], i["conversation_id"]) for i in items}
    assert titles["Buy milk"] == ("Groceries", str(home))
    assert titles["Fares dropped to $412."] == ("Trip to Lisbon", str(other))
    assert [i["needs_you"] for i in items] == [False, False, False, True, False, False]
    task = items[4]
    assert (task["task"], task["due"]) == ("task Fares dropped to $412.", f"{at(3):%a %H:%M}")
    assert items[2]["task"] == "the price"
    helper = items[1]
    assert helper["chat_id"] is not None  # the helper's own chat, to read its whole work


async def test_new_is_what_arrived_after_the_user_last_looked(feed: Rig) -> None:
    home = await feed.chat("Groceries")
    await feed.run(home, "reminder", "Before the feed", "delivered", 1)
    async with feed.client() as c:
        first = await get(c)
        # The first look: what came before the feed existed is not new.
        assert (first["unread"], [i["new"] for i in first["items"]]) == (0, [False])
        mark = first["seen_at"]
        assert (await get(c))["seen_at"] == mark  # looking again moves nothing

        later = datetime.fromisoformat(mark) + timedelta(milliseconds=1)
        await asyncio.sleep(0.01)  # both arrive before now: seeing them is not "in the future"
        async with feed.sessions.begin() as session:
            job = JobRow(kind="reminder", text="x", timezone="UTC", first_at=later)
            session.add(job)
            await session.flush()
            for n, text in enumerate(["Call mom", "Water plants"]):
                session.add(
                    JobRunRow(
                        job_id=job.id,
                        conversation_id=home,
                        text=text,
                        due_at=later,
                        delivered_at=later + timedelta(milliseconds=n),
                        late=False,
                        after=0,
                        outcome="delivered",
                    )
                )
        now = await get(c)
        assert now["unread"] == 2
        assert [(i["text"], i["new"]) for i in now["items"]] == [
            ("Water plants", True),
            ("Call mom", True),
            ("Before the feed", False),
        ]

        # Seen up to "Call mom": what arrived after it stays new.
        seen = await c.post("/feed/seen", json={"until": now["items"][1]["at"]})
        assert seen.status_code == 200
        assert (seen.json()["unread"], seen.json()["items"][0]["new"]) == (1, True)
        # The mark never moves back.
        back = await c.post("/feed/seen", json={"until": mark})
        assert back.json()["unread"] == 1
        # Nor past now: a clock ahead of the gateway's cannot hide what comes next.
        ahead = (datetime.now(UTC) + timedelta(days=1)).isoformat()
        assert (await c.post("/feed/seen", json={"until": ahead})).json()["unread"] == 0
        assert datetime.fromisoformat(
            json.loads((feed.config_dir / "feed.json").read_text())["seen_at"]
        ) <= datetime.now(UTC)
        # A time without its zone is refused, never guessed.
        naive = await c.post("/feed/seen", json={"until": "2026-12-03T10:00:00"})
        assert naive.status_code == 422
    assert (feed.config_dir / "feed.json").parent.stat().st_mode & 0o777 == 0o700


async def test_the_feed_needs_the_token(feed: Rig) -> None:
    async with feed.client(token="t0ken-for-tests") as c:
        assert (await c.get("/feed")).status_code == 401
        until = {"until": datetime.now(UTC).isoformat()}
        assert (await c.post("/feed/seen", json=until)).status_code == 401
    assert not (feed.config_dir / "feed.json").exists()


async def test_a_trashed_chat_never_crowds_out_the_others(feed: Rig) -> None:
    """Each source's limit counts only chats that are not in the trash (Devin, PR #101)."""
    kept = await feed.chat("Groceries")
    busy = await feed.chat("Hourly")
    await feed.run(kept, "reminder", "Buy milk", "delivered", 1)
    await feed.watch(kept, "The price fell.", "reported", 1)
    await feed.helper(kept, "done", "A helper finished: Milk")
    await feed.workflow(kept, "done", "Compare finished")
    for n in range(5):  # newer than everything above, more than the limit
        await feed.run(busy, "reminder", f"Stretch {n}", "delivered", 10 + n)
        await feed.watch(busy, f"Changed {n}", "reported", 10 + n)
        await feed.helper(busy, "done", f"A helper finished: {n}")
        await feed.workflow(busy, "done", f"Run {n} finished")
    await feed.store.move_to_trash(busy)

    async with feed.client() as c:
        items = (await get(c, limit=4))["items"]

    assert sorted(i["text"] for i in items) == [
        "A helper finished: Milk",
        "Buy milk",
        "Compare finished",
        "The price fell.",
    ]


async def test_a_workflow_waiting_for_approval_points_at_the_step_holding_the_card(
    feed: Rig,
) -> None:
    """A step's card is in its helper's chat, not the chat the run reports to: each "waiting"
    item names the chat of its own step while that step waits. A fan-out can wait in two
    steps at once: each item opens its own card, and answering one leaves the other."""
    home = await feed.chat("Home")
    store = feed.workflows.store
    run = await store.add(
        CATALOG[0],
        {},
        [
            NewStep(0, 0, "compare", "Compare", "phone A", (), ()),
            NewStep(0, 1, "compare", "Compare", "phone B", (), ()),
        ],
        conversation_id=home,
        started_by="user",
        turn_id=None,
    )
    chats = {}
    for row in await store.steps(run.id):
        chats[row.id] = await feed.chat(None)
        await feed.helpers.store.add(
            parent_id=home,
            root_id=home,
            chat_id=chats[row.id],
            coordinator_id=None,
            depth=1,
            title="Compare",
            brief="compare",
            request=None,
            turn_id=None,
            step_id=row.id,
        )
        assert await store.set_step_status(row.id, "working")
        assert await store.set_step_status(row.id, "waiting")
        await store.notice(run, "waiting", f"Step {row.id} waits", step_id=row.id)
    first, second = chats

    async def opens() -> dict[str, str | None]:
        async with feed.client() as c:
            items = (await c.get("/feed")).json()["items"]
        return {i["text"]: i["chat_id"] for i in items if i["kind"] == "workflow"}

    assert await opens() == {
        f"Step {first} waits": str(chats[first]),
        f"Step {second} waits": str(chats[second]),
    }
    assert await store.set_step_status(first, "working")  # answered: that step goes on
    assert await opens() == {
        f"Step {first} waits": None,
        f"Step {second} waits": str(chats[second]),
    }
    async with feed.client() as c:
        items = (await c.get("/feed")).json()["items"]
    assert {i["conversation_id"] for i in items if i["kind"] == "workflow"} == {str(home)}


async def test_a_step_that_waits_again_points_only_its_newest_waiting_line_at_the_card(
    feed: Rig,
) -> None:
    """One step can ask twice: once the first card is answered and the step waits again, only
    the newest line opens the step's chat. The answered one stays history, or it would come
    back as waiting while the second card is open."""
    home = await feed.chat("Home")
    store = feed.workflows.store
    run = await store.add(
        CATALOG[0],
        {},
        [NewStep(0, 0, "compare", "Compare", "phone A", (), ())],
        conversation_id=home,
        started_by="user",
        turn_id=None,
    )
    (row,) = await store.steps(run.id)
    step_chat = await feed.chat(None)
    await feed.helpers.store.add(
        parent_id=home,
        root_id=home,
        chat_id=step_chat,
        coordinator_id=None,
        depth=1,
        title="Compare",
        brief="compare",
        request=None,
        turn_id=None,
        step_id=row.id,
    )
    assert await store.set_step_status(row.id, "working")
    assert await store.set_step_status(row.id, "waiting")
    await store.notice(run, "waiting", "First card waits", step_id=row.id)
    assert await store.set_step_status(row.id, "working")  # answered
    assert await store.set_step_status(row.id, "waiting")  # and it asks again
    await store.notice(run, "waiting", "Second card waits", step_id=row.id)
    await open_card(feed.store, step_chat)  # the second card, in the step's chat
    await open_card(feed.store, home)  # and an unrelated one in the chat the run reports to

    async with feed.client() as c:
        items = (await c.get("/feed")).json()["items"]
    opens = {i["text"]: i["chat_id"] for i in items if i["kind"] == "workflow"}
    assert opens == {"First card waits": None, "Second card waits": str(step_chat)}
    # the answered line never borrows the reporting chat's card
    open_now = {i["text"]: i["card_open"] for i in items if i["kind"] == "workflow"}
    assert open_now == {"First card waits": False, "Second card waits": True}


async def open_card(store: Store, chat: uuid.UUID, card: str = "a1") -> None:
    """A turn paused on one approval card in ``chat``."""
    call = ToolCall(id=f"c-{card}", name="send_email", arguments_json='{"value": "pay it"}')
    request = ApprovalRequest(id=card, call=call, tool="send_email", arguments={"value": "pay it"})
    await store.save_turn(
        chat,
        messages=[Message.user("pay the bill"), Message.assistant(tool_calls=(call,))],
        pending=[request],
    )


async def test_card_open_says_which_asking_items_still_wait_now(feed: Rig) -> None:
    """Home asks once which items still wait, with the conversation endpoint's own count."""
    asks = await feed.chat("Bills")
    other = await feed.chat("Groceries")
    await feed.run(asks, "task", "", "needs_approval", 1)
    await feed.run(other, "reminder", "Buy milk", "delivered", 2)

    async with feed.client() as c:
        before = {i["text"]: i for i in (await get(c))["items"]}
        # the task's card was answered or dropped: history says it asked, nothing waits now
        assert (before[""]["needs_you"], before[""]["card_open"]) == (True, False)
        assert before["Buy milk"]["card_open"] is False

        await open_card(feed.store, asks)
        waiting = {i["text"]: i for i in (await get(c))["items"]}
        assert (waiting[""]["needs_you"], waiting[""]["card_open"]) == (True, True)
        listed = (await c.get(f"/conversations/{asks}")).json()["pending_approvals"]
        assert [a["id"] for a in listed] == ["a1"]  # the same card the chat shows

        await feed.store.decide(asks, "a1", approved=False)
        after = {i["text"]: i for i in (await get(c))["items"]}
        assert (after[""]["needs_you"], after[""]["card_open"]) == (True, False)
