"""Panels on Home (ADR 0101): made as a preview in a chat, added only with the user's yes, filled
by a run in their own chat, and kept as they were when a refresh does not work."""

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx2
import pytest
from pydantic import SecretStr

from enzo.agent.service import ConversationService
from enzo.brain import Message, ToolCall
from enzo.brain.fake import ScriptedBrain
from enzo.brain.router import Router
from enzo.config import Settings
from enzo.gateway.app import create_app
from enzo.panels.runner import PanelRunner
from enzo.panels.store import Panels
from enzo.panels.tools import panel_tools
from enzo.schedule import Background, Bus, Runner, Schedule
from enzo.store.repository import Store
from enzo.tools.registry import ToolRegistry
from tests.agent import tools as t
from tests.gateway.test_api import client, config, events, new_conversation

SUMMARY = {"type": "summary", "text": "Two parcels arrive **Thursday**."}
STAT = {"type": "stat", "value": "2", "label": "parcels", "change": None}


def call(name: str, arguments: dict[str, Any], cid: str = "c1") -> Message:
    return Message.assistant(
        tool_calls=(ToolCall(id=cid, name=name, arguments_json=json.dumps(arguments)),)
    )


def make(**more: Any) -> Message:
    body = {
        "title": "Packages",
        "icon": "package",
        "prompt": "My packages: what is coming and when.",
    }
    return call("make_panel", {**body, **more}, "m1")


def show(*blocks: dict[str, Any], cid: str = "s1") -> Message:
    return call("show_panel", {"blocks": list(blocks)}, cid)


@dataclass
class Rig:
    store: Store
    brain: ScriptedBrain
    svc: ConversationService
    schedule: Schedule
    runner: PanelRunner
    config_dir: Path

    def app_client(self, token: str | None = None) -> httpx2.AsyncClient:
        bus = self.runner._bus
        background = Background(self.schedule, bus, Runner(self.schedule, bus))
        app = create_app(
            Settings(
                env="test",
                config_dir=self.config_dir,
                api_token=SecretStr(token) if token else None,
            ),
            service=self.svc,
            background=background,
        )
        app.state.panels = self.runner
        return httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url="http://enzo")

    async def ask(self, c: httpx2.AsyncClient, words: str = "make me a panel") -> None:
        chat = await new_conversation(c)
        r = await c.post(f"/conversations/{chat}/turns", json={"message": words})
        assert events(r.text)[-1][0] == "done"

    async def home(self, c: httpx2.AsyncClient) -> dict[str, Any]:
        found: dict[str, Any] = (await c.get("/home")).json()
        return found

    async def added(self, c: httpx2.AsyncClient, title: str = "Packages") -> dict[str, Any]:
        """Make a panel in a chat, and say yes to its preview."""
        self.brain._script.extend(
            [
                make(title=title),
                show(SUMMARY),
                Message.assistant("Filled."),
                Message.assistant("Here is the preview."),
            ]
        )
        await self.ask(c)
        (made,) = [p for p in await self.previews() if p.title == title]
        r = await c.post(f"/panels/{made.id}/add", json={"token": made.preview_token})
        assert r.status_code == 200, r.text
        found: dict[str, Any] = r.json()
        return found

    async def previews(self) -> list[Any]:
        return await self.runner.panels.previews(datetime.now(UTC) - timedelta(days=1))


@pytest.fixture
async def rig(store: Store, tmp_path: Path) -> AsyncIterator[Rig]:
    brain = ScriptedBrain([])
    schedule = Schedule(store.engine)
    router = Router(config(), build=lambda _c: brain, available=lambda _c: True)
    registry = ToolRegistry(list(t.registry()._tools.values()))
    svc = ConversationService(store, router, registry)
    runner = PanelRunner(Panels(store.engine), schedule, svc, Bus())
    for tool in panel_tools(runner):
        registry.register(tool)
    made = Rig(store, brain, svc, schedule, runner, tmp_path / "config")
    try:
        yield made
    finally:
        await runner.stop()


def user_panels(home: dict[str, Any]) -> list[dict[str, Any]]:
    return [p for p in home["panels"] if not p["builtin"]]


async def test_a_made_panel_is_a_preview_and_nothing_is_scheduled_until_the_yes(rig: Rig) -> None:
    rig.brain._script.extend(
        [make(), show(SUMMARY, STAT), Message.assistant("Filled."), Message.assistant("Preview!")]
    )
    async with rig.app_client() as c:
        await rig.ask(c)
        (preview,) = await rig.previews()
        assert (preview.title, preview.state, preview.every) == ("Packages", "preview", "daily")
        assert [b.type for b in preview.blocks or []] == ["summary", "stat"]
        assert preview.chat_id is not None  # it ran in a chat of its own
        # The preview is not on Home as a panel, and nothing is scheduled to refresh it.
        home = await rig.home(c)
        assert user_panels(home) == []
        assert [(n["kind"], n["opens"]["conversation_id"]) for n in home["needs_you"]] == [
            ("panel", str(preview.chat_id))
        ]
        assert await rig.schedule.active() == []
        assert (
            await rig.schedule.claim_tasks(datetime.now(UTC) + timedelta(days=30), kind="panel")
            == []
        )
        # What the chat can show: the blocks and the token that the yes must name.
        stored = (await c.get(f"/conversations/{preview.chat_id}/messages")).json()
        assert stored[0]["role"] == "user"
    result = next(m for m in rig.brain.calls[-1].messages if m.role == "tool").parts[0]
    text: str = result.content  # type: ignore[union-attr]  # fenced: it came from outside content
    body = json.loads(text[text.index("{") : text.rindex("}") + 1])
    assert body["token"] == preview.preview_token
    assert body["state"] == "preview"
    assert [b["type"] for b in body["blocks"]] == ["summary", "stat"]


async def test_only_the_previews_own_token_adds_it(rig: Rig) -> None:
    rig.brain._script.extend(
        [make(), show(SUMMARY), Message.assistant("ok"), Message.assistant("ok")]
    )
    async with rig.app_client() as c:
        await rig.ask(c)
        (preview,) = await rig.previews()
        wrong = await c.post(f"/panels/{preview.id}/add", json={"token": "not-the-token"})
        assert wrong.status_code == 409
        assert user_panels(await rig.home(c)) == []
        assert await rig.schedule.active() == []  # a refused yes left no job behind
        assert (await c.post("/panels/9999/add", json={"token": "x"})).status_code == 409

        added = await c.post(f"/panels/{preview.id}/add", json={"token": preview.preview_token})
        assert added.status_code == 200
        panel = added.json()
        assert (panel["state"], panel["every"], panel["builtin"]) == ("on", "daily", False)
        (on,) = user_panels(await rig.home(c))
        assert on["blocks"] == [SUMMARY]
        # The job refreshes it daily, starting one day on; the user's list of tasks is untouched.
        job = await rig.schedule.get((await rig.runner.panels.get(preview.id)).job_id)  # type: ignore[union-attr,arg-type]
        assert job is not None
        assert (job.kind, job.repeat, job.status) == ("panel", "daily", "active")
        assert timedelta(hours=23) < job.next_run_at - datetime.now(UTC) <= timedelta(days=1)  # type: ignore[operator]
        assert await rig.schedule.active() == []
        assert (await c.get("/scheduled")).json()["scheduled"] == []
        # The yes is used up: the same token adds nothing twice.
        again = await c.post(f"/panels/{preview.id}/add", json={"token": preview.preview_token})
        assert again.status_code == 409
        assert (await rig.runner.panels.get(preview.id)) is not None


async def test_a_refresh_that_fails_keeps_the_old_blocks_and_says_why(rig: Rig) -> None:
    async with rig.app_client() as c:
        panel = await rig.added(c)
        pid = int(panel["key"])
        # A run that ends without show_panel.
        rig.brain._script.append(Message.assistant("I looked but showed nothing."))
        assert (await c.post(f"/panels/{pid}/refresh")).status_code == 200
        await rig.runner.settle()
        (failed,) = user_panels(await rig.home(c))
        assert (failed["state"], failed["blocks"]) == ("failed", [SUMMARY])
        assert failed["reason"] == "It ended without showing the panel."
        # Blocks that fail the schema (seven of them) are refused to the run, which reads why.
        rig.brain._script.extend([show(*[SUMMARY] * 7), Message.assistant("gave up")])
        await c.post(f"/panels/{pid}/refresh")
        await rig.runner.settle()
        (bad,) = user_panels(await rig.home(c))
        assert (bad["state"], bad["blocks"]) == ("failed", [SUMMARY])
        assert bad["reason"] == "It ended without showing the panel."
        refused = [m for m in rig.brain.calls[-1].messages if m.role == "tool"][-1]
        assert "at most 6" in refused.parts[0].content  # type: ignore[union-attr]
        # A good run puts it right.
        rig.brain._script.extend([show(STAT), Message.assistant("done")])
        await c.post(f"/panels/{pid}/refresh")
        await rig.runner.settle()
        (fine,) = user_panels(await rig.home(c))
        assert (fine["state"], fine["reason"], fine["blocks"]) == ("on", None, [STAT])
        assert fine["refreshed_at"] is not None


async def test_a_run_that_fixes_its_blocks_after_a_refusal_succeeds(rig: Rig) -> None:
    async with rig.app_client() as c:
        panel = await rig.added(c)
        rig.brain._script.extend(
            [
                show({"type": "chart", "values": [1]}, cid="s1"),
                show(STAT, cid="s2"),
                Message.assistant("done"),
            ]
        )
        await c.post(f"/panels/{panel['key']}/refresh")
        await rig.runner.settle()
        (found,) = user_panels(await rig.home(c))
        assert (found["state"], found["blocks"]) == ("on", [STAT])


async def test_removing_a_panel_cancels_its_job(rig: Rig) -> None:
    async with rig.app_client() as c:
        panel = await rig.added(c)
        pid = int(panel["key"])
        stored = await rig.runner.panels.get(pid)
        assert stored is not None
        assert stored.job_id is not None
        assert (await c.delete(f"/panels/{pid}")).status_code == 204
        job = await rig.schedule.get(stored.job_id)
        assert job is not None
        assert (job.status, job.next_run_at) == ("cancelled", None)
        assert user_panels(await rig.home(c)) == []
        assert (await c.delete(f"/panels/{pid}")).status_code == 404
        # Nothing of it is left to run.
        far = datetime.now(UTC) + timedelta(days=30)
        assert await rig.schedule.claim_tasks(far, kind="panel") == []


async def test_panels_keep_the_users_order_and_move_one_place_at_a_time(rig: Rig) -> None:
    async with rig.app_client() as c:
        keys = [(await rig.added(c, title))["key"] for title in ("One", "Two", "Three")]

        async def order() -> list[str]:
            return [p["title"] for p in user_panels(await rig.home(c))]

        assert await order() == ["One", "Two", "Three"]
        assert (await c.patch(f"/panels/{keys[2]}", json={"move": "up"})).status_code == 200
        assert await order() == ["One", "Three", "Two"]
        await c.patch(f"/panels/{keys[0]}", json={"move": "down"})
        assert await order() == ["Three", "One", "Two"]
        await c.patch(f"/panels/{keys[2]}", json={"move": "up"})  # already first: stays
        assert await order() == ["Three", "One", "Two"]
        await c.patch(f"/panels/{keys[1]}", json={"move": "down"})  # already last: stays
        assert await order() == ["Three", "One", "Two"]
        assert (await c.patch(f"/panels/{keys[0]}", json={"move": "sideways"})).status_code == 422
        assert (await c.patch("/panels/9999", json={"move": "up"})).status_code == 404
        # A new panel goes last, after the user's order, and built-ins stay first.
        await rig.added(c, "Four")
        assert await order() == ["Three", "One", "Two", "Four"]
        assert [p["builtin"] for p in (await rig.home(c))["panels"]][:3] == [True] * 3


async def test_a_due_panel_runs_in_its_own_chat_and_its_spending_is_enzos_own(rig: Rig) -> None:
    async with rig.app_client() as c:
        panel = await rig.added(c)
        stored = await rig.runner.panels.get(int(panel["key"]))
        assert stored is not None
        rig.brain._script.extend([show(STAT), Message.assistant("done")])
        await rig.runner.tick(datetime.now(UTC) + timedelta(days=2))  # the runner's clock
        await rig.runner.settle()
        (found,) = user_panels(await rig.home(c))
        assert found["blocks"] == [STAT]
        assert found["refreshing"] is False
        assert stored.chat_id is not None
        # The job moved on and recorded the run; the run is in the panel's chat, started by
        # Enzo, so Settings → Spending counts it on its own line like a task's.
        job = await rig.schedule.get(stored.job_id)  # type: ignore[arg-type]
        assert job is not None
        assert (job.runs, job.status) == (1, "active")
        spent = await rig.store.calls_between(
            datetime.now(UTC) - timedelta(days=1), datetime.now(UTC) + timedelta(days=1)
        )
        in_chat = [s.by_enzo for s in spent if s.chat == stored.chat_id]
        assert in_chat == [True] * 4  # the preview's two calls and this run's two
        # Its runs are never in the feed or the list of what is scheduled.
        assert await rig.schedule.latest(10) == []


async def test_show_panel_works_only_in_a_panels_own_chat(rig: Rig) -> None:
    rig.brain._script.extend([show(SUMMARY), Message.assistant("tried")])
    async with rig.app_client() as c:
        await rig.ask(c, "show a panel")
        result = next(m for m in rig.brain.calls[-1].messages if m.role == "tool").parts[0]
        assert result.is_error  # type: ignore[union-attr]
        assert "panel's own run" in result.content  # type: ignore[union-attr]
        assert await rig.runner.panels.listed() == []


async def test_a_secret_is_never_kept_in_a_panel(rig: Rig) -> None:
    rig.brain._script.extend(
        [make(prompt="Show me the account with password: hunter2"), Message.assistant("no")]
    )
    async with rig.app_client() as c:
        await rig.ask(c)
        result = next(m for m in rig.brain.calls[-1].messages if m.role == "tool").parts[0]
        assert "never keeps those" in result.content  # type: ignore[union-attr]
        assert await rig.previews() == []


async def test_a_user_panel_can_be_hidden_and_shown_and_unknown_ones_are_not_found(
    rig: Rig,
) -> None:
    async with rig.app_client() as c:
        panel = await rig.added(c)
        key = panel["key"]
        assert (await c.post(f"/home/panels/{key}/hide")).status_code == 204
        (hidden,) = user_panels(await rig.home(c))
        assert (hidden["hidden"], hidden["blocks"]) == (True, [])
        assert (await c.post(f"/home/panels/{key}/show")).status_code == 204
        assert user_panels(await rig.home(c))[0]["blocks"] == [SUMMARY]
        assert (await c.post("/home/panels/9999/hide")).status_code == 404


async def test_panel_endpoints_need_the_token_and_the_runner(rig: Rig, store: Store) -> None:
    async with rig.app_client(token="t0ken-for-tests") as c:
        for method, path in (
            ("POST", "/panels/1/add"),
            ("POST", "/panels/1/refresh"),
            ("DELETE", "/panels/1"),
        ):
            assert (
                await c.request(method, path, json={"token": "x"} if "add" in path else None)
            ).status_code == 401
    async with client(ConversationService(store, rig.svc.router, ToolRegistry([]))) as c:
        assert (await c.post("/panels/1/refresh")).status_code == 503
