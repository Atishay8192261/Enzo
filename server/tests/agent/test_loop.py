import asyncio
import json
import time
from typing import Any

import pytest

from enzo.agent.approvals import approval_request
from enzo.agent.history import open_calls
from enzo.agent.loop import (
    CLOSE,
    CUT_CALL,
    DEFAULT_MAX_STEPS,
    SCREEN_STEPS,
    UNCHANGED,
    AgentEvent,
    ApprovalNeeded,
    ToolFinished,
    ToolStarted,
    TurnDone,
    TurnOutcome,
    run_turn,
)
from enzo.brain import (
    BrainResponse,
    Message,
    RateLimitError,
    TextDelta,
    TextPart,
    ToolCall,
    ToolResult,
    Usage,
)
from enzo.brain.config import BrainConfig, BrainsConfig
from enzo.brain.fake import ScriptedBrain
from enzo.brain.provider import BrainProvider
from enzo.brain.router import Router
from enzo.tools import ToolRegistry, tool
from enzo.tools.registry import Prepared
from tests.agent import tools as t
from tests.agent.tools import Args

USER = [Message.user("do the thing")]


def make_router(brain: ScriptedBrain) -> Router:
    config = BrainsConfig.model_validate(
        {
            "brains": {
                "main": {"api": "anthropic", "model": "m", "api_key_env": "KEY", "tier": "balanced"}
            },
        }
    )

    def build(_: BrainConfig) -> BrainProvider:
        return brain

    return Router(config, build=build, available=lambda _c: True)


def call(name: str, value: Any, cid: str = "c1") -> ToolCall:
    return ToolCall(id=cid, name=name, arguments_json=json.dumps({"value": value}))


def calls(*items: ToolCall) -> Message:
    return Message.assistant(tool_calls=items)


def results(messages: tuple[Message, ...] | list[Message]) -> list[ToolResult]:
    return [p for m in messages if m.role == "tool" for p in m.parts if isinstance(p, ToolResult)]


async def run(
    brain: ScriptedBrain, registry: ToolRegistry, history: list[Message] | None = None, **kw: Any
) -> tuple[list[AgentEvent], TurnOutcome]:
    events = [e async for e in run_turn(make_router(brain), registry, history or USER, **kw)]
    done = events[-1]
    assert isinstance(done, TurnDone)
    return events, done.outcome


async def test_plain_answer_streams_and_finishes() -> None:
    events, out = await run(ScriptedBrain([Message.assistant("all done here")]), t.registry())
    assert [e.text for e in events if isinstance(e, TextDelta)] == ["all", "done", "here"]
    assert (out.stop, out.text, out.steps) == ("final_answer", "all done here", 1)
    assert len(out.brain_calls) == 1


async def test_three_tools_in_sequence_complete_in_order() -> None:
    """Spec §4.3: a task that needs 3 tools in sequence completes in order."""
    brain = ScriptedBrain(
        [
            calls(call("step", "a")),
            calls(call("step", "b", "c2")),
            calls(call("step", "c", "c3")),
            Message.assistant("did a, b and c"),
        ]
    )
    registry = t.registry()
    _, out = await run(brain, registry)
    assert t.ran == [("step", "a"), ("step", "b"), ("step", "c")]
    assert (out.stop, out.text, out.steps) == ("final_answer", "did a, b and c", 4)
    last_seen = brain.calls[-1].messages
    assert [json.loads(r.content) for r in results(last_seen)] == [
        {"value": "did a"},
        {"value": "did b"},
        {"value": "did c"},
    ]


async def test_invalid_call_is_rejected_before_running_then_retried() -> None:
    """Spec §4.3: invalid argument rejected before execution, then retried correctly."""
    brain = ScriptedBrain(
        [calls(call("step", 42)), calls(call("step", "fixed", "c2")), Message.assistant("ok")]
    )
    registry = t.registry()
    _, out = await run(brain, registry)
    assert t.ran == [("step", "fixed")]
    (first_result,) = results(brain.calls[1].messages)
    assert first_result.is_error
    assert "value: Input should be a valid string" in first_result.content
    assert out.stop == "final_answer"


async def test_a_looping_task_stops_at_max_steps_with_a_report() -> None:
    """Spec §4.3: a task that would loop stops at the limit. It is asked for its answer once, and
    when it asks for a step instead, Enzo says what was tried."""
    brain = ScriptedBrain([calls(call("step", str(i), f"c{i}")) for i in range(10)])
    _, out = await run(brain, t.registry(), max_steps=3)
    assert (out.stop, out.steps, len(brain.calls)) == ("max_steps", 3, 4)
    assert "Stopped after 3 steps" in out.text
    assert "Tried: Doing 0, Doing 1, Doing 2." in out.text
    assert "Still open: do the thing" in out.text


async def test_a_job_out_of_steps_still_ends_with_an_answer() -> None:
    steps = [calls(call("step", str(i), f"c{i}")) for i in range(2)]
    brain = ScriptedBrain([*steps, Message.assistant("Two are done, one is left.")])
    _, out = await run(brain, t.registry(), max_steps=2)
    assert (out.stop, out.text, out.steps) == ("final_answer", "Two are done, one is left.", 2)
    last = brain.calls[-1]
    assert (last.messages[-1], last.tool_choice) == (CLOSE, "none")
    assert last.tools == brain.calls[0].tools  # the same prompt, so it is read from the cache
    assert CLOSE not in out.messages


@pytest.mark.parametrize(("needs", "asks"), [(DEFAULT_MAX_STEPS + 4, 21), (99, SCREEN_STEPS + 1)])
async def test_a_long_job_goes_on_when_nobody_stronger_can_take_it(needs: int, asks: int) -> None:
    steps = [calls(call("step", str(i), f"c{i}")) for i in range(needs)]
    brain = ScriptedBrain([*steps[: asks - 1], Message.assistant("All of it is done.")])
    _, out = await run(brain, t.registry())
    assert (out.stop, out.text, len(brain.calls)) == ("final_answer", "All of it is done.", asks)
    assert len(t.ran) == min(needs, SCREEN_STEPS)


async def test_a_look_that_never_changes_is_not_done_a_third_time_in_a_row() -> None:
    looked: list[str] = []

    @tool(name="look", description="Looks.", reads=True)
    async def look(args: Args) -> t.Out:
        looked.append(args.value)
        return t.Out(value=args.value)

    def asks(value: str, n: int) -> Message:
        return calls(call("look", value, f"l{n}"))

    script = [asks("a", 1), asks("a", 2), asks("a", 3), asks("b", 4), asks("a", 5)]
    brain = ScriptedBrain([*script, Message.assistant("done")])
    _, out = await run(brain, ToolRegistry([look]))
    assert looked == ["a", "a", "b", "a"]  # something else came in between
    assert UNCHANGED in results(out.messages)[2].content


async def test_the_max_steps_report_is_plain_words_and_only_the_users_request() -> None:
    """The report reaches the user: steps in plain words, never tool names (§10.3), and the
    request as they wrote it, without the context note or the memory that rode with it."""
    looping = [calls(call("step", "again", f"c{i}")) for i in range(2)]
    failing = [calls(call("boom", f"x{i}", f"b{i}")) for i in range(2)]
    brain = ScriptedBrain([*looping, *failing, Message.assistant(" ")])
    asked = Message(
        role="user",
        parts=(
            TextPart(text="check the status"),
            TextPart(text="[sent 2026-11-25T09:00:00+00:00; timezone: Europe/Paris]"),
            TextPart(text="Relevant memory from Enzo's records: - #3 Lives in Lyon"),
        ),
    )
    _, out = await run(brain, t.registry(), [asked], max_steps=4)
    assert out.stop == "max_steps"
    assert "Tried: Doing again (2 times), Working on a step (failed, 2 times)." in out.text
    assert "step" not in out.text.replace("steps", "").replace("a step", "")
    assert "boom" not in out.text
    assert out.text.endswith("Still open: check the status")


async def test_parallel_calls_run_together_and_answer_in_one_message() -> None:
    brain = ScriptedBrain(
        [calls(call("step", "x", "c1"), call("step", "y", "c2")), Message.assistant("done")]
    )
    started = time.perf_counter()
    events, out = await run(brain, t.registry())
    assert time.perf_counter() - started < 0.19  # two 0.1s tools, concurrently
    tool_messages = [m for m in out.messages if m.role == "tool"]
    assert len(tool_messages) == 1
    assert [r.call_id for r in results(tool_messages)] == ["c1", "c2"]
    kinds = [type(e).__name__ for e in events if isinstance(e, ToolStarted | ToolFinished)]
    assert kinds == ["ToolStarted", "ToolStarted", "ToolFinished", "ToolFinished"]


async def test_a_failing_tool_never_crashes_the_turn() -> None:
    brain = ScriptedBrain([calls(call("boom", "x")), Message.assistant("that tool failed, sorry")])
    _, out = await run(brain, t.registry())
    assert out.stop == "final_answer"
    assert out.tool_outcomes[0].status == "failed"


async def test_irreversible_tools_wait_for_approval_of_the_exact_call() -> None:
    email = call("send_email", "hello bob")
    registry = t.registry()
    brain = ScriptedBrain([calls(email), Message.assistant("sent it")])
    events, paused = await run(brain, registry)
    assert paused.stop == "approval_pending"
    assert t.ran == []  # nothing sent without approval
    (request,) = paused.pending
    assert [e.request for e in events if isinstance(e, ApprovalNeeded)] == [request]
    assert request.arguments == {"value": "hello bob"}

    # Resume with the user's yes for this exact call.
    _, done = await run(brain, registry, list(paused.messages), decisions={request.id: True})
    assert t.ran == [("send_email", "hello bob")]
    assert (done.stop, done.text) == ("final_answer", "sent it")


def test_changed_content_needs_a_new_approval() -> None:
    a = approval_request(call("send_email", "hello bob"), Args(value="hello bob"))
    b = approval_request(call("send_email", "hello BOB"), Args(value="hello BOB"))
    again = approval_request(call("send_email", "hello bob"), Args(value="hello bob"))
    later = approval_request(call("send_email", "hello bob", "other-id"), Args(value="hello bob"))
    assert a.id != b.id
    assert a.id == again.id  # the same request, asked again on resume: the same approval
    assert a.id != later.id  # the same action requested again later: a new approval (ADR 0014)


async def test_an_earlier_yes_never_approves_the_same_action_requested_again() -> None:
    first = call("send_email", "hello bob", "c1")
    approved = approval_request(first, Args(value="hello bob"))
    brain = ScriptedBrain([calls(call("send_email", "hello bob", "c2")), Message.assistant("x")])
    _, out = await run(brain, t.registry(), decisions={approved.id: True})
    assert out.stop == "approval_pending"  # asked again, not sent on last week's yes
    assert t.ran == []


async def test_a_yes_answers_its_own_call_once_even_if_the_brain_repeats_its_id() -> None:
    email = call("send_email", "hello bob", "c1")
    request = approval_request(email, Args(value="hello bob"))
    # After the approved call runs, the brain asks for the very same call, id and all.
    brain = ScriptedBrain([calls(email), calls(email), Message.assistant("sent twice?")])
    registry = t.registry()
    _, paused = await run(brain, registry)
    assert paused.stop == "approval_pending"
    _, out = await run(brain, registry, list(paused.messages), decisions={request.id: True})
    assert t.ran == [("send_email", "hello bob")]  # once, on the user's yes
    assert out.stop == "approval_pending"  # the repeat waits for a card of its own


async def test_a_saved_yes_never_runs_a_call_of_a_new_turn() -> None:
    email = call("send_email", "hello bob", "c1")
    request = approval_request(email, Args(value="hello bob"))
    brain = ScriptedBrain([calls(email), Message.assistant("x")])
    _, out = await run(brain, t.registry(), decisions={request.id: True})
    assert out.stop == "approval_pending"  # last turn's yes, same id: asked again
    assert t.ran == []


async def test_an_approval_for_other_content_does_not_unlock_a_call() -> None:
    old = approval_request(call("send_email", "draft 1"), Args(value="draft 1"))
    brain = ScriptedBrain([calls(call("send_email", "draft 2")), Message.assistant("x")])
    _, out = await run(brain, t.registry(), decisions={old.id: True})
    assert out.stop == "approval_pending"
    assert t.ran == []


async def test_a_declined_action_is_reported_to_the_brain_not_run() -> None:
    email = call("send_email", "hi")
    request = approval_request(email, Args(value="hi"))
    brain = ScriptedBrain([calls(email), Message.assistant("ok, not sending")])
    registry = t.registry()
    _, paused = await run(brain, registry)
    _, out = await run(brain, registry, list(paused.messages), decisions={request.id: False})
    assert t.ran == []
    assert out.tool_outcomes[0].status == "declined"
    assert out.text == "ok, not sending"


def reply(message: Message, stop: str) -> BrainResponse:
    return BrainResponse(
        provider="fake",
        model="m",
        message=message,
        stop_reason=stop,
        usage=Usage(input_tokens=1, output_tokens=1),
        latency_ms=0,
    )


async def test_refusal_ends_the_turn() -> None:
    _, out = await run(
        ScriptedBrain([reply(Message.assistant("I can't help with that."), "refusal")]),
        t.registry(),
    )
    assert (out.stop, out.text) == ("refusal", "I can't help with that.")


async def test_cut_off_tool_calls_are_never_run_and_history_stays_consistent() -> None:
    registry = t.registry()
    cut = reply(calls(call("step", "partial")), "max_tokens")
    brain = ScriptedBrain([cut, cut, cut])
    _, out = await run(brain, registry)
    assert out.stop == "truncated"
    assert t.ran == []
    assert out.messages[-1].role == "tool"  # answered, so a resume will not run it either
    # Resuming the stored history asks the brain again instead of running the cut-off call.
    _, resumed = await run(
        ScriptedBrain([Message.assistant("retrying differently")]), registry, list(out.messages)
    )
    assert t.ran == []
    assert resumed.stop == "final_answer"


async def test_a_cut_off_tool_call_is_made_again_whole() -> None:
    registry = t.registry()
    cut = reply(calls(call("step", "partial")), "max_tokens")
    brain = ScriptedBrain([cut, calls(call("step", "whole")), Message.assistant("done")])
    _, out = await run(brain, registry)
    assert (out.stop, out.text) == ("final_answer", "done")
    assert t.ran == [("step", "whole")]
    assert CUT_CALL in results(out.messages)[0].content


async def test_brain_failure_is_reported_honestly() -> None:
    brain = ScriptedBrain([RateLimitError("slow down", provider="fake", model="m")])
    _, out = await run(brain, t.registry())
    assert out.stop == "brain_failure"
    assert "slow down" in out.text
    # Spec §1.3.4 step 1: the failed attempt is recorded, not lost with the error.
    assert [(c.brain, c.outcome) for c in out.brain_calls] == [("main", "rate_limit")] * 3


async def test_over_budget_stops_before_calling_the_brain() -> None:
    brain = ScriptedBrain([Message.assistant("never")])
    _, out = await run(brain, t.registry(), budget_tokens=10, max_output_tokens=50)
    assert out.stop == "over_budget"
    assert brain.calls == []


async def test_stop_request_ends_the_turn_before_the_next_brain_call() -> None:
    stop = asyncio.Event()
    stop.set()
    brain = ScriptedBrain([Message.assistant("never")])
    _, out = await run(brain, t.registry(), stop=stop)
    assert out.stop == "cancelled"
    assert brain.calls == []


async def test_an_interrupted_turn_resumes_without_asking_again() -> None:
    """Spec §6.1: interrupt mid-task, resume from where it stopped."""
    history = [*USER, calls(call("step", "pending"))]  # stored right after the brain asked
    brain = ScriptedBrain([Message.assistant("finished")])
    _, out = await run(brain, t.registry(), history)
    assert t.ran == [("step", "pending")]
    assert out.stop == "final_answer"
    assert len(brain.calls) == 1  # the earlier plan was not re-requested


async def test_stop_ends_a_wait_between_two_tries(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("enzo.tries.WAITS_S", (30.0, 30.0))
    stop, tried = asyncio.Event(), []

    @tool(name="look", description="Looks.", reads=True)
    async def look(_: Args) -> t.Out:
        tried.append(1)
        asyncio.get_running_loop().call_soon(stop.set)
        raise TimeoutError

    brain = ScriptedBrain([calls(call("look", "x")), Message.assistant("never")])
    async with asyncio.timeout(5):
        _, out = await run(brain, ToolRegistry([look]), stop=stop)
    assert out.stop == "cancelled"
    assert tried == [1]


async def test_stop_ends_the_look_up_before_a_card(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("enzo.tries.WAITS_S", (30.0, 30.0))
    stop = asyncio.Event()

    async def looks_up(_: Args) -> Prepared[Args]:
        asyncio.get_running_loop().call_soon(stop.set)
        raise TimeoutError

    @tool(name="send", description="Sends.", requires_approval=True, prepare=looks_up)
    async def send(_: Args) -> t.Out:
        raise AssertionError

    brain = ScriptedBrain([calls(call("send", "x")), Message.assistant("never")])
    async with asyncio.timeout(5):
        _, out = await run(brain, ToolRegistry([send]), stop=stop)
    assert out.stop == "cancelled"
    assert not open_calls(out.messages)
