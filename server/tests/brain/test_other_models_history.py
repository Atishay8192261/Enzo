"""A chat another model wrote, as the next model's company takes it (ADR 0136). The real SDKs run;
only HTTP is simulated."""

import json
from typing import Any

import httpx2
import pytest

from enzo.brain import BadRequestError, Message, NativePart, ToolCall, ToolResult
from enzo.brain.adapters.anthropic_brain import to_wire_messages
from enzo.brain.adapters.openai_brain import to_wire_input
from enzo.brain.models import TextPart
from enzo.brain.tokens import estimate_tokens
from tests.brain.test_openai_brain import REASONING, TEXT, brain, response, streaming


def step(call_id: str, said: str = "") -> list[Message]:
    call = ToolCall(id=call_id, name="look", arguments_json="{}")
    return [
        Message.assistant(said, tool_calls=(call,)),
        Message.tool(ToolResult(call_id=call_id, name="look", content=f"found by {call_id}")),
    ]


def ids(wire: list[dict[str, Any]]) -> tuple[list[str], list[str]]:
    blocks = [b for m in wire for b in m["content"] if isinstance(b, dict)]
    return (
        [b["id"] for b in blocks if b["type"] == "tool_use"],
        [b["tool_use_id"] for b in blocks if b["type"] == "tool_result"],
    )


def test_call_ids_of_any_model_are_ones_claude_takes() -> None:
    """Kimi names its calls "functions.look:0", and small local servers start again at 0 in every
    reply. Claude takes letters, digits, _ and -, each id once: anything else fails the chat."""
    history = [Message.user("go"), *step("functions.look:0"), *step("functions.look:0"), *step("c")]
    calls, results = ids(to_wire_messages(history)[1])
    assert calls == results
    assert len(set(calls)) == 3
    assert calls[2] == "c"  # a fine one stays
    assert all(c.replace("_", "").replace("-", "").isalnum() and len(c) <= 64 for c in calls)
    assert ids(to_wire_messages(history)[1]) == (calls, results)  # the same each time: cached


def test_call_ids_are_ones_openai_takes_and_its_own_stay() -> None:
    own = {"type": "function_call", "call_id": "x" * 64, "name": "look", "arguments": "{}"}
    call = ToolCall(id="x" * 64, name="look", arguments_json="{}")
    mine = Message(
        role="assistant", parts=(NativePart(provider="openai", payload={"output": [own]}), call)
    )
    answer = Message.tool(ToolResult(call_id="x" * 64, name="look", content="ok"))
    wire = to_wire_input([*step("y" * 90), mine, answer], "openai")
    called = [i["call_id"] for i in wire if i.get("type") == "function_call"]
    answered = [i["call_id"] for i in wire if i.get("type") == "function_call_output"]
    assert called == answered
    assert max(map(len, called)) <= 64
    assert called[1] == "x" * 64


def test_a_reply_with_nothing_but_thinking_is_not_sent_empty_to_claude() -> None:
    native = NativePart(provider="openai", payload={"output": [REASONING]})
    history = [
        Message.user("a"),
        Message(role="assistant", parts=(native,)),
        Message.assistant(" \n"),
        Message.user("b"),
    ]
    wire = to_wire_messages(history)[1]
    assert [m["role"] for m in wire] == ["user", "user"]


def test_thinking_the_next_company_never_gets_is_not_counted() -> None:
    """It was counted at full size, so a chat was summarized long before a small model was full."""
    hidden = NativePart(
        provider="openai", payload={"output": [{"encrypted_content": "e" * 40_000}]}
    )
    history = [Message.user("a"), Message(role="assistant", parts=(hidden, TextPart(text="hi")))]
    assert estimate_tokens(history, provider="local") < 100
    assert estimate_tokens(history, provider="openai") > 5_000
    assert estimate_tokens(history) > 5_000  # whoever does not say gets the cautious figure


REFUSED = {
    "error": {
        "message": "The encrypted content enc-xyz could not be verified.",
        "type": "invalid_request_error",
        "code": "invalid_encrypted_content",
    }
}
OLD = [
    Message.user("a"),
    Message(
        role="assistant",
        parts=(
            NativePart(provider="openai", payload={"output": [REASONING, TEXT]}),
            TextPart(text="Hel|lo"),
        ),
    ),
    Message.user("b"),
]


def refusing(seen: list[dict[str, Any]], *, always: bool = False) -> Any:
    good = streaming(response([TEXT]))

    def handler(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        seen.append(body)
        if always or "enc-xyz" in json.dumps(body):
            return httpx2.Response(400, json=REFUSED)
        return good(request)

    return handler


async def test_a_chat_goes_on_under_another_sign_in() -> None:
    """OpenAI's hidden thinking opens only where it was made. After a sign-in with another account
    every message of the chat would fail; now it goes once more without that thinking."""
    seen: list[dict[str, Any]] = []
    b = brain(refusing(seen))
    await b.chat(OLD, max_output_tokens=50)
    assert len(seen) == 2
    assert "Hel|lo" in json.dumps(seen[1])  # what it said stays
    await b.chat([*OLD, Message.assistant("c"), Message.user("d")], max_output_tokens=50)
    assert len(seen) == 3  # it is not tried again


async def test_a_refusal_that_stays_is_told() -> None:
    seen: list[dict[str, Any]] = []
    with pytest.raises(BadRequestError):
        await brain(refusing(seen, always=True)).chat(OLD, max_output_tokens=50)
    assert len(seen) == 2
