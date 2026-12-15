"""Spec §6.5: never record a proposed action as completed, and date events by when they happened.

A date after the user's today has not happened, so every record that says when something happened
(a memory, a fact about a person, a goal step, a settled tracked item) refuses one. "Today" is the
user's, from the zone their app sent with the turn.
"""

import json
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from enzo.context import timezone_var
from enzo.goals.store import GoalRefusedError, Goals
from enzo.memory import Memory, memory_tools
from enzo.people import People, Tracked, TrackedRefusedError, people_tools
from enzo.schedule import Schedule
from enzo.store.repository import Store
from enzo.today import not_yet, user_today
from enzo.tools.registry import ToolRegistry
from tests.people.helpers import call

#: UTC+14 and UTC-11: 25 hours apart, so their dates always differ.
AHEAD = "Pacific/Kiritimati"
BEHIND = "Pacific/Pago_Pago"


@pytest.fixture
def in_zone() -> Iterator[None]:
    token = timezone_var.set(AHEAD)
    yield
    timezone_var.reset(token)


def tomorrow() -> date:
    return user_today() + timedelta(days=1)


def test_today_is_the_users_today() -> None:
    there = datetime.now(UTC).astimezone(ZoneInfo(AHEAD)).date()
    token = timezone_var.set(AHEAD)
    try:
        assert not_yet(there) is None
    finally:
        timezone_var.reset(token)
    token = timezone_var.set(BEHIND)
    try:
        assert not_yet(there) is not None  # still yesterday (or earlier) there
    finally:
        timezone_var.reset(token)


@pytest.mark.usefixtures("in_zone")
async def test_a_memory_of_something_that_has_not_happened_is_refused(
    store: Store, tmp_path: Path
) -> None:
    memory = Memory(store.engine, tmp_path / "Enzo")
    registry = ToolRegistry(memory_tools(memory))
    ahead = await registry.execute(
        call("m1", "remember", text="Flew to NYC.", kind="fact", happened_on=tomorrow())
    )
    assert ahead.status == "failed"
    assert "has not happened yet" in ahead.result.content
    assert await memory.all() == []
    today = await registry.execute(
        call("m2", "remember", text="Flew to NYC.", kind="fact", happened_on=user_today())
    )
    assert today.status == "ok"
    plan = await registry.execute(call("m3", "remember", text="Plans to fly to NYC.", kind="fact"))
    assert plan.status == "ok"  # a plan without a date it happened is fine


@pytest.mark.usefixtures("in_zone")
async def test_a_persons_event_that_has_not_happened_is_refused(
    store: Store, tmp_path: Path
) -> None:
    people = People(store.engine, tmp_path / "Enzo")
    registry = ToolRegistry(people_tools(people, Tracked(store.engine)))
    fact = {"kind": "other", "text": "Graduated", "happened_on": str(tomorrow())}
    ahead = await registry.execute(
        call(
            "p1", "note_person", name="Notyet Rao", facts=[{"kind": "likes", "text": "jazz"}, fact]
        )
    )
    assert ahead.status == "failed", ahead.result.content
    assert "has not happened yet" in ahead.result.content
    assert await people.find("Notyet Rao") == []  # nothing of the call was saved
    fact["happened_on"] = str(user_today())
    done = await registry.execute(call("p2", "note_person", name="Notyet Rao", facts=[fact]))
    assert done.status == "ok", done.result.content
    assert json.loads(done.result.content)["created"] is True


@pytest.mark.usefixtures("in_zone")
async def test_a_goal_step_or_item_done_on_a_later_day_is_refused(
    store: Store, tmp_path: Path
) -> None:
    goals = Goals(store.engine, tmp_path / "Enzo", Schedule(store.engine))
    goal = await goals.create("Run a 10K", steps=["Sign up"])
    with pytest.raises(GoalRefusedError, match="has not happened yet"):
        await goals.progress(
            goal.id, done=[1], evidence="Signed up.", basis="user_confirmed", happened_on=tomorrow()
        )
    assert [s.done for s in (await goals.open())[0].steps] == [False]
    await goals.progress(
        goal.id, done=[1], evidence="Signed up.", basis="user_confirmed", happened_on=user_today()
    )

    tracked = Tracked(store.engine)
    item = await tracked.track("Refund from Notyet Co", kind="waiting_for")
    with pytest.raises(TrackedRefusedError, match="has not happened yet"):
        await tracked.close(
            item.id,
            outcome="done",
            evidence="The refund arrived.",
            basis="user_confirmed",
            happened_on=tomorrow(),
        )
    closed = await tracked.close(
        item.id, outcome="done", evidence="The refund arrived.", basis="user_confirmed"
    )
    assert closed.status == "done"
