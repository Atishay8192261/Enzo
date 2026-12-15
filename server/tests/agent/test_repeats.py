"""A call that just failed is not run again unchanged (spec §14 "tool loop")."""

import asyncio
import json

from enzo.agent.loop import ApprovalNeeded, ToolFinished
from enzo.brain import Message, ToolCall
from enzo.brain.fake import ScriptedBrain
from enzo.tools import ToolRegistry, tool
from tests.agent import tools as t
from tests.agent.test_loop import call, calls, results, run
from tests.agent.tools import Args, Out

posted: list[str] = []


@tool(name="post", description="Post a note.", requires_approval=True)
async def post(args: Args) -> Out:
    posted.append(args.value)
    msg = "the server said no"
    raise RuntimeError(msg)


def last_error(brain: ScriptedBrain) -> dict[str, str]:
    result = results(brain.calls[-1].messages)[-1]
    assert result.is_error
    parsed: dict[str, str] = json.loads(result.content)
    return parsed


async def test_the_same_failing_call_is_not_run_a_second_time() -> None:
    brain = ScriptedBrain(
        [
            calls(call("boom", "x", "b1")),
            calls(call("boom", "x", "b2")),
            Message.assistant("it failed"),
        ]
    )
    events, out = await run(brain, t.registry())
    assert t.ran == [("boom", "x")]
    error = last_error(brain)
    assert error["error"] == "not_run"
    assert "already failed" in error["message"]
    assert "exploded" in error["message"]
    assert [e.outcome.status for e in events if isinstance(e, ToolFinished)] == [
        "failed",
        "not_run",
    ]
    assert out.stop == "final_answer"


async def test_the_same_spelling_with_other_spacing_counts_as_the_same_call() -> None:
    again = ToolCall(id="b2", name="boom", arguments_json='{ "value" : "x" }')
    brain = ScriptedBrain([calls(call("boom", "x", "b1")), calls(again), Message.assistant("ok")])
    await run(brain, t.registry())
    assert t.ran == [("boom", "x")]


async def test_other_arguments_or_a_step_that_worked_in_between_run_again() -> None:
    brain = ScriptedBrain(
        [
            calls(call("boom", "x", "b1")),
            calls(call("boom", "y", "b2")),
            calls(call("step", "fix it", "s1")),
            calls(call("boom", "x", "b3")),
            Message.assistant("tried"),
        ]
    )
    await run(brain, t.registry())
    assert t.ran == [("boom", "x"), ("boom", "y"), ("step", "fix it"), ("boom", "x")]


async def test_a_failure_in_an_earlier_turn_does_not_count() -> None:
    first = ScriptedBrain([calls(call("boom", "x", "b1")), Message.assistant("failed")])
    _, done = await run(first, t.registry())
    later = [*done.messages, Message.user("try once more")]
    brain = ScriptedBrain([calls(call("boom", "x", "b2")), Message.assistant("failed again")])
    await run(brain, t.registry(), later)
    assert t.ran == [("boom", "x")]
    assert json.loads(results(brain.calls[-1].messages)[-1].content)["error"] == "failed"


async def test_a_repeated_call_that_needs_a_yes_never_asks_again() -> None:
    posted.clear()
    registry = ToolRegistry([post])
    brain = ScriptedBrain([calls(call("post", "hi", "p1"))])
    events, paused = await run(brain, registry)
    (asked,) = [e.request for e in events if isinstance(e, ApprovalNeeded)]
    brain = ScriptedBrain([calls(call("post", "hi", "p2")), Message.assistant("could not post")])
    events, out = await run(brain, registry, list(paused.messages), decisions={asked.id: True})
    assert posted == ["hi"]
    assert not [e for e in events if isinstance(e, ApprovalNeeded)]
    assert last_error(brain)["error"] == "not_run"
    assert out.stop == "final_answer"


async def test_an_action_the_user_said_no_to_is_not_asked_again_this_turn() -> None:
    brain = ScriptedBrain([calls(call("send_email", "hi", "e1"))])
    events, paused = await run(brain, t.registry())
    (asked,) = [e.request for e in events if isinstance(e, ApprovalNeeded)]
    brain = ScriptedBrain(
        [
            calls(call("step", "look again", "s1")),
            calls(call("send_email", "hi", "e2")),
            Message.assistant("I did not send it"),
        ]
    )
    events, out = await run(brain, t.registry(), list(paused.messages), decisions={asked.id: False})
    assert not [e for e in events if isinstance(e, ApprovalNeeded)]
    assert ("send_email", "hi") not in t.ran
    error = last_error(brain)
    assert error["error"] == "declined"
    assert "already said no" in error["message"]
    assert out.stop == "final_answer"


async def test_a_changed_action_after_a_no_asks_again() -> None:
    brain = ScriptedBrain([calls(call("send_email", "hi", "e1"))])
    events, paused = await run(brain, t.registry())
    (asked,) = [e.request for e in events if isinstance(e, ApprovalNeeded)]
    brain = ScriptedBrain([calls(call("send_email", "hello instead", "e2"))])
    events, out = await run(brain, t.registry(), list(paused.messages), decisions={asked.id: False})
    assert [e for e in events if isinstance(e, ApprovalNeeded)]
    assert out.stop == "approval_pending"


slow_runs: list[str] = []


@tool(name="slow", description="Slow the first time.", timeout_s=0.05)
async def slow(args: Args) -> Out:
    slow_runs.append(args.value)
    if len(slow_runs) == 1:
        await asyncio.sleep(1)
    return Out(value="done")


async def test_a_call_that_timed_out_may_be_tried_again() -> None:
    slow_runs.clear()
    brain = ScriptedBrain(
        [calls(call("slow", "x", "s1")), calls(call("slow", "x", "s2")), Message.assistant("ok")]
    )
    await run(brain, ToolRegistry([slow]))
    assert slow_runs == ["x", "x"]
    assert not results(brain.calls[-1].messages)[-1].is_error


async def test_another_tool_with_the_same_arguments_runs() -> None:
    brain = ScriptedBrain(
        [calls(call("boom", "x", "b1")), calls(call("step", "x", "s1")), Message.assistant("ok")]
    )
    await run(brain, t.registry())
    assert t.ran == [("boom", "x"), ("step", "x")]


async def test_a_no_in_an_earlier_turn_still_lets_a_new_request_ask() -> None:
    brain = ScriptedBrain([calls(call("send_email", "hi", "e1"))])
    events, paused = await run(brain, t.registry())
    (asked,) = [e.request for e in events if isinstance(e, ApprovalNeeded)]
    brain = ScriptedBrain([Message.assistant("not sent")])
    _, done = await run(brain, t.registry(), list(paused.messages), decisions={asked.id: False})
    later = [*done.messages, Message.user("ok, send it now")]
    brain = ScriptedBrain([calls(call("send_email", "hi", "e2"))])
    events, out = await run(brain, t.registry(), later)
    assert [e for e in events if isinstance(e, ApprovalNeeded)]
    assert out.stop == "approval_pending"
