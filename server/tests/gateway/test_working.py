"""The gateway says what it works on, so closing the last window never cuts it off (spec §9.2)."""

import asyncio
from collections.abc import AsyncIterator
from datetime import datetime
from pathlib import Path

import pytest

from enzo.brain import Message
from enzo.schedule import Runner, Schedule
from enzo.schedule.bus import Bus
from enzo.schedule.store import Delivery, TaskEnd
from enzo.store.repository import Store
from tests.gateway.test_feed import Rig
from tests.subagents.fakes import close_all, rig


@pytest.fixture(autouse=True)
async def _helpers_end_with_their_test(store: Store) -> AsyncIterator[None]:
    """Left open, a later test's cleanup asks this test's closed database for them, and the
    connection that opens is never closed."""
    yield
    await close_all()


async def test_a_reply_counts_until_it_is_saved(store: Store, tmp_path: Path) -> None:
    r = Rig(store, tmp_path)
    held = asyncio.create_task(asyncio.sleep(60))
    chat = await store.create_conversation()
    async with r.client() as client:
        assert (await client.get("/working")).json() == {"jobs": 0}
        r.helpers.service._running[chat] = held  # a turn is being set up
        assert (await client.get("/working")).json() == {"jobs": 1}
    held.cancel()


async def test_the_users_message_that_waits_for_a_turn_counts_too(store: Store) -> None:
    r = rig(store, {"REVIEW": [Message.assistant("Reviewed."), Message.assistant("And yours.")]})
    held = r.brain.hold("REVIEW", 1)
    chat = await store.create_conversation()
    await r.service.send(chat, "REVIEW", origin="schedule")
    await r.until(lambda: r.brain.asked["REVIEW"] == 1)
    waits = asyncio.create_task(r.service.send(chat, "mine"))
    await r.until(lambda: r.service._waiting[chat] == 1)
    assert r.service.working() == 1  # one chat is at work
    held.set()
    await waits
    await r.service.wait_idle(chat)
    assert r.service.working() == 0


class NothingDue(Schedule):
    """No database: the runner is stopped at any moment here, a query it runs included."""

    def __init__(self) -> None:
        pass

    async def recover(self, *_: object) -> list[TaskEnd]:
        return []

    async def claim_due(self, now: datetime | None = None) -> list[Delivery]:
        return []

    async def next_due(self) -> datetime | None:
        return None


async def test_the_gateway_does_not_stop_itself_while_a_reply_runs() -> None:
    idle: list[bool] = []
    runner = Runner(NothingDue(), Bus(), tick_s=0.01, on_idle=lambda: idle.append(True))
    jobs = 1
    runner._busy = lambda: jobs > 0
    runner.start()
    try:
        await asyncio.sleep(0.1)
        assert idle == []
        jobs = 0
        async with asyncio.timeout(5):
            while not idle:  # noqa: ASYNC110 - the runner has no event for a tick
                await asyncio.sleep(0.01)
    finally:
        await runner.stop()
