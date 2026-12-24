"""The conversation service on its own: one turn at a time per chat, even when two messages
arrive at the same moment."""

import asyncio
import uuid
from datetime import UTC, datetime

import pytest
from asyncpg.exceptions import DiskFullError
from sqlalchemy.exc import DBAPIError

from enzo import disk
from enzo.agent.service import TurnFailed, TurnInProgressError, TurnMeta, _sent_at
from enzo.brain import Message, TextPart
from enzo.brain.fake import ScriptedBrain
from enzo.store.repository import Store
from tests.gateway.test_api import service


class Slow:
    """A turn hook that takes a moment when a message arrives, as recalling memory does."""

    async def moved_on(self, conversation_id: uuid.UUID) -> None:
        await asyncio.sleep(0.05)

    async def turn_ended(self, conversation_id: uuid.UUID, stop: str | None) -> None:
        pass

    async def stop(self, conversation_id: uuid.UUID) -> bool:
        return False


async def test_two_messages_sent_at_once_never_start_two_turns(store: Store) -> None:
    """Regression: the chat was only marked busy once its turn had started, after several awaits
    (history, memory), so two sends at the same moment both started a turn and interleaved the
    transcript. A helper's report arriving while the user types does exactly that."""
    brain = ScriptedBrain([Message.assistant("one"), Message.assistant("two")])
    svc = service(store, {"m-main": brain})
    svc.add_hook(Slow())
    cid = await store.create_conversation()
    got = await asyncio.gather(svc.send(cid, "a"), svc.send(cid, "b"), return_exceptions=True)
    refused = [g for g in got if isinstance(g, TurnInProgressError)]
    started = [g for g in got if not isinstance(g, BaseException)]
    assert (len(refused), len(started)) == (1, 1)
    assert [type(e).__name__ async for e in started[0]][-1] == "TurnDone"
    await svc.wait_idle(cid)
    assert not svc.running(cid)
    # A refused start frees nothing it did not hold: the next message goes through.
    assert [type(e).__name__ async for e in await svc.send(cid, "c")][-1] == "TurnDone"


async def test_the_brain_sees_when_a_message_was_sent_in_the_users_zone(store: Store) -> None:
    """Found live: at 20:30 in California (04:30 the next day in UTC) a model read "tomorrow at 9"
    from the UTC date and set it a day late. The note now gives the user's own clock and offset."""
    brain = ScriptedBrain([Message.assistant("ok")])
    svc = service(store, {"m-main": brain})
    cid = await store.create_conversation()
    sent = datetime(2026, 12, 18, 4, 30, tzinfo=UTC)
    meta = TurnMeta(timezone="America/Los_Angeles", device="web", received_at=sent)
    async for _ in await svc.send(cid, "remind me tomorrow at 9", meta):
        pass
    seen = brain.calls[0].messages[-1].parts[-1]
    assert isinstance(seen, TextPart)
    assert seen.text.startswith("[sent 2026-12-17T20:30:00-08:00; timezone: America/Los_Angeles;")
    # Read back as the same instant (quiet hours use it, ADR 0071).
    assert _sent_at(brain.calls[0].messages[-1]) == sent


async def test_a_full_disk_is_said_in_plain_words(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Found on a full disk: the chat showed Postgres' error with the SQL of the insert."""
    svc = service(store, {"m-main": ScriptedBrain([Message.assistant("ok")])})
    cid = await store.create_conversation()

    async def full(*_: object, **__: object) -> None:
        raise DBAPIError("INSERT INTO messages …", {}, DiskFullError("could not extend file"))

    monkeypatch.setattr(store, "save_turn", full)
    events = [e async for e in await svc.send(cid, "hello")]
    assert [e.message for e in events if isinstance(e, TurnFailed)] == [disk.FULL]
