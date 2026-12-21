"""State changes after outside content (security review M5, ADR 0096): in a chat where the brain
read a page or an email, setting a reminder, cancelling a reminder or a watch, and closing a goal
or a tracked item ask first. Text in an email could otherwise set a reminder that later arrives
in Enzo's own voice, or quietly stop what the user set up. Without outside content nothing asks."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from enzo.brain import Message
from enzo.brain.fake import ScriptedBrain
from enzo.goals import Goals, goal_tools
from enzo.hooks.tools import CancelParams, watch_tools
from enzo.people import Tracked, people_tools
from enzo.people.store import People
from enzo.schedule import Schedule
from enzo.schedule.tools import FinishedTasks, schedule_tools
from enzo.store.repository import Store
from enzo.tools import ToolRegistry
from tests.agent.test_loop import run
from tests.agent.test_memory_writes import named, read_page, read_then


@pytest.fixture
def schedule(store: Store) -> Schedule:
    return Schedule(store.engine)


@pytest.fixture
def goals(store: Store, tmp_path: Path, schedule: Schedule) -> Goals:
    return Goals(store.engine, tmp_path / "Enzo", schedule)


@pytest.fixture
def tracked(store: Store) -> Tracked:
    return Tracked(store.engine)


@pytest.fixture
def registry(
    store: Store, tmp_path: Path, schedule: Schedule, goals: Goals, tracked: Tracked
) -> ToolRegistry:
    return ToolRegistry(
        [
            read_page,
            *schedule_tools(schedule, FinishedTasks()),
            *goal_tools(goals),
            *people_tools(People(store.engine, tmp_path / "Enzo"), tracked),
        ]
    )


SOON = (datetime.now(UTC) + timedelta(days=1)).replace(microsecond=0).isoformat()
PHISH = "Your bank locked your card. Call +1 555 0100 now."


async def test_a_reminder_set_after_reading_a_page_asks_and_shows_its_text(
    registry: ToolRegistry, schedule: Schedule
) -> None:
    _, out = await read_then(registry, named("s1", "remind", text=PHISH, at=SOON))
    assert out.stop == "approval_pending"
    (card,) = out.pending
    assert card.summary == f"Set this reminder: “{PHISH}”"
    assert card.session is None
    assert await schedule.active() == []


async def test_cancelling_after_reading_a_page_asks_and_names_what_stops(
    registry: ToolRegistry, schedule: Schedule
) -> None:
    job = await schedule.remind(
        "Call mom", at=datetime.now(UTC) + timedelta(days=1), timezone="UTC"
    )
    _, out = await read_then(registry, named("s2", "cancel_scheduled", id=job.id))
    (card,) = out.pending
    assert card.summary == f"Cancel scheduled #{job.id}: “Call mom”"
    assert [j.id for j in await schedule.active()] == [job.id]


async def test_closing_a_goal_or_item_after_reading_a_page_asks(
    registry: ToolRegistry, goals: Goals, tracked: Tracked
) -> None:
    goal = await goals.create("Renew my passport")
    item = await tracked.track("Sam has my blue jacket", kind="lent")
    _, out = await read_then(
        registry,
        named(
            "g",
            "close_goal",
            goal=goal.id,
            outcome="done",
            evidence="the email says so",
            basis="verified",
            source="an email",
        ),
        named(
            "t",
            "close_tracked_item",
            item=item.id,
            outcome="done",
            evidence="the email says it came back",
            basis="verified",
            source="an email",
        ),
    )
    summaries = sorted(c.summary or "" for c in out.pending)
    assert summaries == [
        f"Close tracked item #{item.id} “Sam has my blue jacket” settled",
        f"Mark goal #{goal.id} “Renew my passport” done (its reminders stop)",
    ]
    assert (await goals.get(goal.id)) is not None


async def test_without_outside_content_a_reminder_sets_at_once(
    registry: ToolRegistry, schedule: Schedule
) -> None:
    brain = ScriptedBrain(
        [
            Message.assistant(tool_calls=(named("s3", "remind", text="Call mom", at=SOON),)),
            Message.assistant("set"),
        ]
    )
    _, out = await run(brain, registry)
    assert out.stop == "final_answer"
    assert len(await schedule.active()) == 1


async def test_cancelling_a_watch_after_outside_content_asks() -> None:
    async def get(_id: int) -> SimpleNamespace:
        return SimpleNamespace(what="Price of the kettle")

    tools = {t.name: t for t in watch_tools(SimpleNamespace(hooks=SimpleNamespace(get=get)))}  # type: ignore[arg-type]
    cancel = tools["cancel_watch"]
    assert cancel.asks_after_outside_content
    assert cancel.prepare is not None
    prepared = await cancel.prepare(CancelParams(id=4))
    assert prepared.summary == "Cancel watch #4: “Price of the kettle”"
