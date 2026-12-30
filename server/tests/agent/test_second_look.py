"""A reply that claims a job no step did is looked at again, unseen (ADR 0138)."""

import asyncio
import json
from collections.abc import AsyncIterator, Sequence
from typing import Any

import pytest

from enzo.agent.loop import AgentEvent, TurnDone, TurnOutcome, run_turn
from enzo.agent.second_look import LOOK_AGAIN, NOT_DONE
from enzo.brain import BrainResponse, Message, NativePart, RateLimitError, TextDelta, ToolCall
from enzo.brain.config import BrainsConfig, load_config
from enzo.brain.fake import ScriptedBrain
from enzo.brain.models import StreamEvent, ToolChoice, ToolSpec, Usage
from enzo.brain.router import Router
from enzo.tools import ToolRegistry, tool
from tests.agent import tools as t

HERE = "http://127.0.0.1:11434/v1"
ASK = [Message.user("Remind me tomorrow at 9 to call the dentist")]
PROMISE = Message.assistant("I'll set that reminder.")
OK = Message.assistant("OK")


@tool(name="look_up", description="Look something up.", reads=True)
async def look_up(args: t.Args) -> t.Out:
    return t.Out(value=f"found {args.value}")


def registry() -> ToolRegistry:
    made = t.registry()
    made.register(look_up)
    return made


def router(brain: ScriptedBrain, **settings: Any) -> Router:
    main = {"api": "openai-responses", "model": "m", "api_key_env": "KEY", "tier": "balanced"}
    config = BrainsConfig.model_validate({"brains": {"main": {**main, **settings}}})
    return Router(config, build=lambda _: brain, available=lambda _: True)


async def run(
    script: Sequence[Message | BrainResponse | RateLimitError] | ScriptedBrain,
    history: Sequence[Message] = ASK,
    tools: ToolRegistry | None = None,
    base_url: str | None = HERE,
    **kw: Any,
) -> tuple[str, TurnOutcome, ScriptedBrain]:
    """What the user read, how the turn ended, and the brain with what it was sent."""
    brain = script if isinstance(script, ScriptedBrain) else ScriptedBrain(script)
    events: list[AgentEvent] = [
        e
        async for e in run_turn(
            router(brain, base_url=base_url), tools or registry(), history, max_steps=8, **kw
        )
    ]
    done = events[-1]
    assert isinstance(done, TurnDone)
    return "".join(e.text for e in events if isinstance(e, TextDelta)), done.outcome, brain


def step(name: str, value: Any = "1", cid: str = "c1") -> Message:
    call = ToolCall(id=cid, name=name, arguments_json=json.dumps({"value": value}))
    return Message.assistant(tool_calls=(call,))


async def test_a_promise_with_no_step_is_kept() -> None:
    done = Message.assistant("Set.")
    read, out, brain = await run([PROMISE, step("step"), done])
    assert t.ran == [("step", "1")]
    assert (out.stop, out.text) == ("final_answer", "Set.")
    assert read == "".join(["I'll", "set", "that", "reminder.", "Set."])
    assert out.messages[1] == PROMISE  # what the user read stays, then the step
    assert [m.role for m in out.messages] == ["user", "assistant", "assistant", "tool", "assistant"]
    assert len(brain.calls) == len(out.brain_calls) == 3  # nothing after a step that worked


async def test_a_false_saved_is_told_as_not_done() -> None:
    read, out, _ = await run([Message.assistant("Saved."), Message.assistant("**Not done.**")])
    assert read == out.text == out.messages[-1].text == f"Saved.\n\n{NOT_DONE}"
    assert t.ran == []


async def test_the_look_only_adds_its_own_words_to_what_was_sent() -> None:
    """A model's prompt cache covers all but the reply and the check; the chat keeps no trace."""
    _, out, brain = await run([PROMISE, OK])
    first, look = brain.calls
    assert look.messages == (*first.messages, PROMISE, LOOK_AGAIN)
    assert look.tools == first.tools
    assert out.messages == (*ASK, PROMISE)
    assert out.steps == 1
    assert len(out.brain_calls) == 2  # it is paid for


@pytest.mark.parametrize(
    "answer",
    ["OK", "ok.", "OK 👍", "", "I'll set that reminder.", "Sí, todo bien.", "It was an offer."],
)
async def test_any_other_answer_changes_nothing(answer: str) -> None:
    said = Message.assistant("The dentist opens at 8.")
    empty = Message(role="assistant", parts=(NativePart(provider="fake", payload={}),))
    read, out, _ = await run([said, Message.assistant(answer) if answer else empty])
    assert read.replace(" ", "") == "Thedentistopensat8."
    assert out.text == "The dentist opens at 8."
    assert out.messages == (*ASK, said)


async def test_a_step_that_needs_a_yes_asks_on_its_card() -> None:
    _, out, _ = await run([Message.assistant("Sending it now."), step("send_email")])
    assert out.stop == "approval_pending"
    assert t.ran == []
    yes = {out.pending[0].id: True}
    _, after, _ = await run([Message.assistant("Sent.")], out.messages, decisions=yes)
    assert t.ran == [("send_email", "1")]
    assert after.text == "Sent."


async def test_only_one_look_in_a_turn() -> None:
    _, out, brain = await run([PROMISE, step("look_up"), PROMISE])
    assert out.stop == "final_answer"
    assert len(brain.calls) == 3


@pytest.mark.parametrize("before", ["look_up", "set_reminder"])
async def test_reading_or_a_tool_that_does_not_exist_did_nothing(before: str) -> None:
    _, _, brain = await run([step(before), Message.assistant("Saved."), OK])
    assert len(brain.calls) == 3


@pytest.mark.parametrize("kind", ["worked", "failed", "declined"])
async def test_no_look_after_a_step_that_changes_something_was_tried(kind: str) -> None:
    name = {"worked": "step", "failed": "boom", "declined": "send_email"}[kind]
    script = ScriptedBrain([step(name), Message.assistant("I'll do it.")])
    _, out, _ = await run(script)
    if kind == "declined":
        _, out, _ = await run(script, out.messages, decisions={out.pending[0].id: False})
    assert out.text == "I'll do it."
    assert len(script.calls) == 2


@pytest.mark.parametrize(
    "asks",
    ["Want me to set it?", "¿Lo guardo?", "要我设置吗？", "هل أضبطه؟", "**Set it for 9?** 🙂"],  # noqa: RUF001 - other scripts' marks
)
async def test_a_question_is_never_taken_for_a_yes(asks: str) -> None:
    _, out, brain = await run([Message.assistant(asks)])
    assert out.text == asks
    assert len(brain.calls) == 1


async def test_no_look_where_nothing_could_be_done() -> None:
    _, _, brain = await run([PROMISE], tools=ToolRegistry([look_up]))
    assert len(brain.calls) == 1


async def test_a_look_that_fails_or_is_cut_leaves_the_reply() -> None:
    cut = BrainResponse(
        provider="fake",
        model="m",
        message=step("step"),
        stop_reason="max_tokens",
        usage=Usage(input_tokens=1, output_tokens=1),
        latency_ms=0,
    )
    for answer in (RateLimitError("slow down", provider="fake", model="m"), cut):
        _, out, _ = await run([PROMISE, answer])
        assert (out.stop, out.text) == ("final_answer", PROMISE.text)
        assert out.messages == (*ASK, PROMISE)
        assert t.ran == []


async def test_stop_during_the_look_leaves_the_reply() -> None:
    stop = asyncio.Event()

    class Slow(ScriptedBrain):
        async def stream(
            self,
            messages: Sequence[Message],
            *,
            tools: Sequence[ToolSpec] = (),
            tool_choice: ToolChoice = "auto",
            max_output_tokens: int,
        ) -> AsyncIterator[StreamEvent]:
            if messages[-1] == LOOK_AGAIN:
                stop.set()
                await asyncio.sleep(30)
            async for event in super().stream(
                messages,
                tools=tools,
                tool_choice=tool_choice,
                max_output_tokens=max_output_tokens,
            ):
                yield event

    _, out, _ = await run(Slow([PROMISE, step("step")]), stop=stop)
    assert (out.stop, out.text) == ("final_answer", PROMISE.text)
    assert t.ran == []


async def test_only_an_ai_on_this_computer_is_looked_at_unless_the_file_says_so() -> None:
    _, _, brain = await run([PROMISE], base_url=None)
    assert len(brain.calls) == 1
    shipped = load_config().brains.values()
    assert not any(b.looks_again for b in shipped)
    one = next(iter(shipped))
    assert one.model_copy(update={"second_look": True}).looks_again
    for url in (HERE, "http://localhost:8080", "http://[::1]:1234/v1"):
        assert one.model_copy(update={"base_url": url}).looks_again
        assert not one.model_copy(update={"base_url": url, "second_look": False}).looks_again
