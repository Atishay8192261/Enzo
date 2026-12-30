"""A chat never gets stuck: cut-off replies are kept, Stop works mid-reply (#46), and an approval
left open never breaks the history (#39)."""

import asyncio
from collections.abc import AsyncIterator, Sequence

import pytest
from pydantic import BaseModel, ConfigDict

from enzo.agent.history import (
    MOVED_ON,
    NEVER_ANSWERED,
    close_open_calls,
    not_run,
    open_calls,
    repair,
)
from enzo.agent.loop import GO_ON, AgentEvent, TurnDone, TurnOutcome, run_turn
from enzo.brain import (
    BrainResponse,
    Message,
    ProviderConnectionError,
    TextDelta,
    ToolCall,
    ToolResult,
    ToolSpec,
    Usage,
)
from enzo.brain.fake import ScriptedBrain
from enzo.brain.models import StreamEvent, ToolChoice
from enzo.brain.router import InMemoryLedger
from enzo.tools import ToolRegistry, tool
from tests.agent import tools as t
from tests.agent.strict import Stalls, check_history
from tests.agent.test_loop import USER, make_router


class SlowArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: str


class SlowOut(BaseModel):
    value: str


async def test_stop_ends_a_step_that_is_still_running() -> None:
    """Stop during a long step (a test suite, a build) ends it there, not when it finishes: the
    step is cancelled (a command's process group is killed with it) and answered as stopped."""
    started = asyncio.Event()
    cancelled = asyncio.Event()

    @tool(name="slow", description="Takes a minute.")
    async def slow(args: SlowArgs) -> SlowOut:
        started.set()
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            cancelled.set()
            raise
        return SlowOut(value="done")

    call = ToolCall(id="s1", name="slow", arguments_json='{"value": "x"}')
    brain = ScriptedBrain([Message.assistant(tool_calls=(call,)), Message.assistant("never")])
    stop = asyncio.Event()

    async def press_stop() -> None:
        await started.wait()
        stop.set()

    async def turn() -> list[object]:
        registry = ToolRegistry([slow])
        return [e async for e in run_turn(make_router(brain), registry, USER, stop=stop)]

    events, _ = await asyncio.wait_for(asyncio.gather(turn(), press_stop()), timeout=5)
    done = events[-1]
    assert isinstance(done, TurnDone)
    assert (done.outcome.stop, done.outcome.text) == ("cancelled", "Stopped at your request.")
    assert cancelled.is_set()
    assert done.outcome.messages[-1].role == "tool"
    assert [o.status for o in done.outcome.tool_outcomes] == ["stopped"]
    check_history(done.outcome.messages)


async def last(events: AsyncIterator[AgentEvent]) -> TurnOutcome:
    async for event in events:
        if isinstance(event, TurnDone):
            return event.outcome
    raise AssertionError


class CutOff(ScriptedBrain):
    """Streams half a reply, then the connection drops; so do the next ``times``."""

    def __init__(self, script: Sequence[Message], times: int = 99) -> None:
        super().__init__(script)
        self.left = times

    async def stream(
        self,
        messages: Sequence[Message],
        *,
        tools: Sequence[ToolSpec] = (),
        tool_choice: ToolChoice = "auto",
        max_output_tokens: int,
    ) -> AsyncIterator[StreamEvent]:
        if self.left:
            self.left -= 1
            yield TextDelta(text="The robot picked up ")
            yield TextDelta(text="a whisk")
            raise ProviderConnectionError("Connection error.", provider="fake", model="m")
        async for event in super().stream(
            messages, tools=tools, tool_choice=tool_choice, max_output_tokens=max_output_tokens
        ):
            yield event


async def test_a_reply_that_breaks_off_goes_on_from_there_by_itself() -> None:
    brain = CutOff([Message.assistant(" and began.")], times=1)
    events = [e async for e in run_turn(make_router(brain), t.registry(), USER)]
    done = events[-1]
    assert isinstance(done, TurnDone)
    out = done.outcome
    whole = "The robot picked up a whisk and began."
    assert (out.stop, out.text) == ("final_answer", whole)
    # What the user watched and what the chat keeps are one text; Enzo's note is in neither.
    assert out.messages == (*USER, Message.assistant(whole))
    assert [c.outcome for c in out.brain_calls] == ["connection", "ok"]
    (asked,) = brain.calls
    assert asked.messages == (*USER, Message.assistant("The robot picked up a whisk"), GO_ON)


async def test_a_reply_at_its_length_limit_goes_on_a_few_times_at_most() -> None:
    def part(text: str) -> BrainResponse:
        return BrainResponse(
            provider="fake",
            model="m",
            message=Message.assistant(text),
            stop_reason="max_tokens",
            usage=Usage(input_tokens=1, output_tokens=1),
            latency_ms=0.0,
        )

    brain = ScriptedBrain([part("One, "), part("two, "), Message.assistant("three.")])
    out = await last(run_turn(make_router(brain), t.registry(), USER))
    assert (out.stop, out.text) == ("final_answer", "One, two, three.")
    assert out.messages == (*USER, Message.assistant("One, two, three."))
    out = await last(run_turn(make_router(ScriptedBrain([part("x")] * 9)), t.registry(), USER))
    assert (out.stop, out.text) == ("truncated", "xxx")


async def test_stop_ends_the_wait_before_a_reply_goes_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("enzo.tries.WAITS_S", (30.0, 30.0))
    stop = asyncio.Event()
    async with asyncio.timeout(5):
        async for event in run_turn(make_router(CutOff([])), t.registry(), USER, stop=stop):
            if isinstance(event, TextDelta) and event.text == "a whisk":
                asyncio.get_running_loop().call_later(0.05, stop.set)
    assert isinstance(event, TurnDone)
    assert event.outcome.stop == "cancelled"
    assert event.outcome.messages == (*USER, Message.assistant("The robot picked up a whisk"))


async def test_a_reply_cut_off_mid_stream_keeps_what_the_user_saw() -> None:
    events = [e async for e in run_turn(make_router(CutOff([])), t.registry(), USER)]
    done = events[-1]
    assert isinstance(done, TurnDone)
    out = done.outcome
    assert (out.stop, out.failure) == ("brain_failure", "connection")
    assert out.text == (
        "The reply broke off (lost the connection to the model), and Enzo could not go on with it."
    )
    assert out.messages[-1] == Message.assistant("The robot picked up a whisk" * 3)  # saved
    check_history(out.messages)


async def test_stop_ends_a_reply_mid_stream_and_keeps_its_words() -> None:
    brain = Stalls()
    router = make_router(brain)
    stop = asyncio.Event()

    async def press_stop() -> None:
        await brain.started.wait()
        stop.set()

    async def turn() -> list[object]:
        return [e async for e in run_turn(router, t.registry(), USER, stop=stop)]

    events, _ = await asyncio.wait_for(asyncio.gather(turn(), press_stop()), timeout=5)
    done = events[-1]
    assert isinstance(done, TurnDone)
    assert (done.outcome.stop, done.outcome.text) == ("cancelled", "Stopped at your request.")
    assert done.outcome.messages[-1] == Message.assistant("Once upon a time")
    assert brain.cancelled  # the model call itself was cancelled, not left running
    ledger = router.ledger
    assert isinstance(ledger, InMemoryLedger)
    assert [r.outcome for r in ledger.records] == ["cancelled"]  # still on record (§1.3.5)


async def test_stop_before_anything_streamed_keeps_nothing() -> None:
    brain = Stalls(words=())
    stop = asyncio.Event()
    turn = run_turn(make_router(brain), t.registry(), USER, stop=stop)

    async def collect() -> list[object]:
        return [e async for e in turn]

    task = asyncio.create_task(collect())
    await asyncio.wait_for(brain.started.wait(), 5)
    stop.set()
    events = await asyncio.wait_for(task, 5)
    done = events[-1]
    assert isinstance(done, TurnDone)
    assert done.outcome.stop == "cancelled"
    assert done.outcome.messages == tuple(USER)


CALL = ToolCall(id="c1", name="delete_file", arguments_json='{"path": "plan.md"}')
OTHER = ToolCall(id="c2", name="read_file", arguments_json='{"path": "x"}')


def test_open_calls_at_the_end_are_closed_as_not_run() -> None:
    history = [Message.user("delete plan.md"), Message.assistant(tool_calls=(CALL,))]
    assert open_calls(history) == (CALL,)
    closing = close_open_calls(history)
    assert closing == Message.tool(
        ToolResult(call_id="c1", name="delete_file", content=not_run(MOVED_ON), is_error=True)
    )
    assert close_open_calls([*history, closing]) is None
    check_history([*history, closing, Message.user("never mind")])


def test_a_chat_broken_before_the_fix_is_repaired_when_sent() -> None:
    broken = [
        Message.user("delete plan.md"),
        Message.assistant(tool_calls=(CALL, OTHER)),
        Message.user("hello?"),  # the bug: a new message right after an open call
        Message.assistant("hi"),
    ]
    with pytest.raises(Exception, match="No tool output found for function call c1"):
        check_history(broken)
    fixed = repair(broken)
    check_history(fixed)
    assert fixed[2] == Message.tool(
        ToolResult(
            call_id="c1", name="delete_file", content=not_run(NEVER_ANSWERED), is_error=True
        ),
        ToolResult(call_id="c2", name="read_file", content=not_run(NEVER_ANSWERED), is_error=True),
    )
    assert fixed[3:] == broken[2:]


def test_repair_completes_a_partly_answered_reply_in_one_message() -> None:
    answered = ToolResult(call_id="c2", name="read_file", content="text")
    history = [
        Message.user("x"),
        Message.assistant(tool_calls=(CALL, OTHER)),
        Message.tool(answered),
        Message.user("y"),
    ]
    fixed = repair(history)
    check_history(fixed)
    assert len(fixed) == len(history)
    assert fixed[2].parts == (
        answered,
        ToolResult(
            call_id="c1", name="delete_file", content=not_run(NEVER_ANSWERED), is_error=True
        ),
    )


def test_repair_leaves_a_paused_turn_and_valid_history_alone() -> None:
    paused = [Message.user("delete plan.md"), Message.assistant(tool_calls=(CALL,))]
    assert repair(paused) == paused  # resuming runs these calls
    done = [*paused, Message.tool(ToolResult(call_id="c1", name="delete_file", content="ok"))]
    assert repair(done) == done
