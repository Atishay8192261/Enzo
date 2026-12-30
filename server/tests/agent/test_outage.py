"""No AI answers for a while: the turn waits, goes on by itself and delivers (ADR 0139)."""

import asyncio
from collections.abc import AsyncIterator

import pytest

from enzo.agent.loop import AgentEvent, AiAway, TurnDone, run_turn
from enzo.agent.service import SCRIPT_DEVICE, ConversationService, TurnMeta
from enzo.brain import Message
from enzo.brain.errors import ProviderServerError, RateLimitError, UsedUpError
from enzo.brain.fake import ScriptedBrain
from enzo.brain.models import TextDelta
from enzo.brain.router import AllBrainsFailedError
from enzo.gateway.conversations import AI_AWAY, _sse
from enzo.schedule.late import LateReply
from enzo.schedule.notify import LATE_TITLE
from enzo.store.repository import Store
from enzo.tools import ToolRegistry
from tests.agent import tools as t
from tests.agent.test_line import chat_of, killed, started_again
from tests.agent.test_loop import call, calls, make_router, run
from tests.tries.check import Breaks

IDS = {"provider": "fake", "model": "m"}


@pytest.fixture(autouse=True)
def outage(monkeypatch: pytest.MonkeyPatch) -> None:
    t.ran.clear()
    monkeypatch.setattr("enzo.tries.OUTAGE_WAITS_S", (0.01, 0.02))
    monkeypatch.setattr("enzo.tries.OUTAGE_S", 3600.0)


def down(calls: int, *then: Message, words: int = 0) -> Breaks:
    return Breaks(ScriptedBrain(then), calls, words)


def _turn(brain: ScriptedBrain, stop: asyncio.Event | None = None) -> AsyncIterator[AgentEvent]:
    hi = [Message.user("hi")]
    return run_turn(make_router(brain), ToolRegistry([]), hi, stop=stop, patient=True)


async def test_a_turn_waits_until_an_ai_answers_and_does_no_step_twice() -> None:
    real = ScriptedBrain([calls(call("step", "a")), Message.assistant("Done.")])
    brain = Breaks(real, 0, 0)

    async def look(_: object) -> None:  # the AI goes away after the first step
        brain.times = 6

    events, out = await run(brain, t.registry(), checkpoint=look, patient=True)
    # Three quick tries, then one at each wait, further apart up to the longest one.
    assert [e.seconds for e in events if isinstance(e, AiAway)] == [0.01, 0.02, 0.02, 0.02]
    assert (out.stop, out.text) == ("final_answer", "Done.")
    assert t.ran == [("step", "a")]
    assert [c.outcome for c in out.brain_calls] == ["ok", *["connection"] * 6, "ok"]


def test_the_apps_hear_it_in_plain_words() -> None:
    said = _sse(AiAway(30.0))
    assert (said.event, said.data) == ("ai_away", {"text": AI_AWAY})


async def test_a_reply_that_broke_off_goes_on_after_the_outage() -> None:
    brain = down(6, Message.assistant("one two"), Message.assistant(" three."), words=1)
    events = []
    async for event in _turn(brain):
        events.append(event)
        if isinstance(event, TextDelta):
            asyncio.get_running_loop().call_soon(setattr, brain, "words", 0)
    assert isinstance(done := events[-1], TurnDone)
    assert any(isinstance(e, AiAway) for e in events)
    assert done.outcome.text == "one three."


async def test_it_gives_up_after_a_day(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("enzo.tries.OUTAGE_S", 0.05)
    events, out = await run(down(99), ToolRegistry([]), patient=True)
    assert [e.seconds for e in events if isinstance(e, AiAway)] == [0.01, 0.02, 0.02]
    assert (out.stop, out.failure) == ("brain_failure", "connection")


async def test_it_never_asks_before_the_provider_said() -> None:
    busy = RateLimitError("busy", **IDS)
    busy.wait_s = 61.0  # longer than a try waits
    stop = asyncio.Event()
    brain = ScriptedBrain([busy, Message.assistant("never")])
    async for event in _turn(brain, stop):
        if isinstance(event, AiAway):
            assert event.seconds == 61.0
            asyncio.get_running_loop().call_soon(stop.set)
        if isinstance(event, TurnDone):  # Stop ends the wait at once
            assert event.outcome.stop == "cancelled"
    assert len(brain.calls) == 1


async def test_a_used_up_plan_is_no_outage() -> None:
    brain = ScriptedBrain([UsedUpError("Your plan's limit is reached.", **IDS)])
    events, out = await run(brain, ToolRegistry([]), patient=True)
    assert not any(isinstance(e, AiAway) for e in events)
    assert "limit is reached" in out.text


def test_two_ais_wait_for_the_one_that_may_come_back() -> None:
    down, used_up = ProviderServerError("down", **IDS), UsedUpError("used up", **IDS)
    assert AllBrainsFailedError([], [down, used_up]).passing
    assert not AllBrainsFailedError([], [used_up, used_up]).passing


def one(brain: ScriptedBrain, store: Store) -> ConversationService:
    return ConversationService(store, make_router(brain), ToolRegistry([]))


async def test_a_wait_outlives_a_restart_and_is_not_silence(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("enzo.agent.service.QUIET_S", 0.05)
    monkeypatch.setattr("enzo.tries.OUTAGE_WAITS_S", (0.2,))
    svc = one(down(4, Message.assistant("Here.")), store)
    chat = await store.create_conversation()
    async with asyncio.timeout(5):
        heard = [e async for e in await svc.send(chat, "first")]
    assert [type(e).__name__ for e in heard] == ["AiAway", "AiAway", "TextDelta", "TurnDone"]

    monkeypatch.setattr("enzo.tries.OUTAGE_WAITS_S", (30.0,))
    svc = one(down(99), store)
    events = await svc.send(chat, "second")
    async with asyncio.timeout(5):
        assert isinstance(await anext(events), AiAway)
    await killed(svc)
    await started_again(one(ScriptedBrain([Message.assistant("Back.")]), store))
    assert (await chat_of(store, chat))[-2:] == [("user", "second"), ("assistant", "Back.")]


@pytest.mark.parametrize(("long_s", "told"), [(0.02, 1), (0.03, 0)])
async def test_a_late_answer_is_told_and_a_slow_one_is_not(
    store: Store, monkeypatch: pytest.MonkeyPatch, long_s: float, told: int
) -> None:
    monkeypatch.setattr("enzo.schedule.late.LONG_S", long_s)
    monkeypatch.setattr("enzo.tries.OUTAGE_WAITS_S", (0.01,))
    shown = []

    async def notify(title: str, body: str) -> bool:
        shown.append((title, body))
        return True

    svc = one(down(4, Message.assistant("**Sunny** all day.")), store)
    svc.add_finished(LateReply(notify))
    chat = await store.create_conversation()
    _ = [e async for e in await svc.send(chat, "Weather in Austin?")]
    assert shown == [(LATE_TITLE, "Weather in Austin?: Sunny all day.")] * told


async def test_a_script_hears_at_once(store: Store) -> None:
    svc = one(down(99), store)
    chat = await store.create_conversation()
    heard = [e async for e in await svc.send(chat, "hi", TurnMeta(device=SCRIPT_DEVICE))]
    assert [type(e).__name__ for e in heard] == ["TurnDone"]
