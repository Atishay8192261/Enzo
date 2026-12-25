"""Gemini adapter tests: real requests and streams, only HTTP is simulated. Its shapes are Google's
own (Generate Content, function calling and thought signature pages, read 2026-12-24)."""

import json
from collections.abc import Callable
from typing import Any

import httpx2
import pytest

from enzo.accounts.check import check_api_key
from enzo.brain import (
    AuthError,
    BadRequestError,
    BrainError,
    BrainProvider,
    Message,
    NativePart,
    ProviderConnectionError,
    ProviderServerError,
    ProviderTimeoutError,
    RateLimitError,
    StreamDone,
    TextDelta,
    ToolCall,
    ToolResult,
    ToolSpec,
    UnsupportedCapabilityError,
)
from enzo.brain.adapters.gemini_brain import NOT_SIGNED, GeminiBrain, schema_of
from enzo.brain.config import BrainConfig
from enzo.brain.errors import KeyAdviceError
from enzo.brain.factory import build_brain
from enzo.brain.models import ImagePart, TextPart
from tests.brain.schemas import SearchWeb

MODEL = "gemini-test"
KEY = "test-key"
SPEC = ToolSpec.from_model("search_web", "Search the web", SearchWeb)
CALL = {"functionCall": {"id": "c1", "name": "search_web", "args": {"query": "x"}}}
SIGNED = {**CALL, "thoughtSignature": "sig-a"}
USAGE = {
    "promptTokenCount": 400,
    "cachedContentTokenCount": 300,
    "candidatesTokenCount": 20,
    "thoughtsTokenCount": 10,
    "totalTokenCount": 430,
}
type Handler = Callable[[httpx2.Request], httpx2.Response]


def brain(handler: Handler, **more: Any) -> GeminiBrain:
    http = httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    return GeminiBrain(model=MODEL, api_key=KEY, client=http, **more)


def chunk(*parts: dict[str, Any], finish: str | None = None, **more: Any) -> dict[str, Any]:
    candidate: dict[str, Any] = {"content": {"role": "model", "parts": list(parts)}}
    return {"candidates": [candidate | ({"finishReason": finish} if finish else {})], **more}


def answers(*chunks: dict[str, Any], seen: list[httpx2.Request] | None = None) -> Handler:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if seen is not None:
            seen.append(request)
        body = "".join(f"data: {json.dumps(c)}\r\n\r\n" for c in chunks)
        return httpx2.Response(200, text=body, headers={"content-type": "text/event-stream"})

    return handler


def sent(messages: list[Message], **more: Any) -> list[dict[str, Any]]:
    contents: list[dict[str, Any]] = brain(answers()).build_request(
        messages, more.pop("tools", ()), "auto", 100
    )["contents"]
    return contents


async def test_streams_text_then_the_whole_reply() -> None:
    seen: list[httpx2.Request] = []
    gemini = brain(
        answers(
            chunk({"text": "Hel"}),
            chunk({"text": "lo"}),
            chunk({"text": "", "thoughtSignature": "end"}, finish="STOP", usageMetadata=USAGE),
            seen=seen,
        ),
        thinking_level="low",
    )
    assert isinstance(gemini, BrainProvider)
    events = [
        e
        async for e in gemini.stream(
            [Message.system("Be brief."), Message.user("Hi")], tools=[SPEC], max_output_tokens=50
        )
    ]
    assert [e.text for e in events if isinstance(e, TextDelta)] == ["Hel", "lo"]
    done = events[-1]
    assert isinstance(done, StreamDone)
    r = done.response
    assert (r.provider, r.text, r.stop_reason) == ("gemini", "Hello", "end_turn")
    usage = r.usage
    assert (usage.input_tokens, usage.output_tokens, usage.cached_input_tokens) == (400, 30, 300)
    # The signature comes in a part of its own, and goes back in one.
    native = r.message.native("gemini")
    assert native is not None
    assert native.payload["parts"] == [{"text": "Hello"}, {"text": "", "thoughtSignature": "end"}]
    request = seen[0]
    assert request.url.path == f"/v1beta/models/{MODEL}:streamGenerateContent"
    assert request.headers["x-goog-api-key"] == KEY
    assert request.headers["x-goog-api-client"].startswith("enzo-agent/")
    assert KEY not in str(request.url)
    body = json.loads(request.content)
    assert body["store"] is False  # else Google keeps what was said for 55 days
    assert body["systemInstruction"] == {"parts": [{"text": "Be brief."}]}
    assert body["contents"] == [{"role": "user", "parts": [{"text": "Hi"}]}]
    assert body["generationConfig"] == {
        "maxOutputTokens": 50,
        "thinkingConfig": {"thinkingLevel": "low"},
    }
    assert body["toolConfig"] == {"functionCallingConfig": {"mode": "AUTO"}}
    assert body["tools"][0]["functionDeclarations"][0]["name"] == "search_web"


async def test_a_tool_loop_goes_back_exactly_as_it_came() -> None:
    second = {"functionCall": {"name": "search_web", "args": {"query": "y"}}}  # no id sent
    reply = await brain(
        answers(chunk({"text": "Let me look."}), chunk(SIGNED, second), chunk(finish="STOP"))
    ).chat([Message.user("Hi")], tools=[SPEC], max_output_tokens=50)
    assert reply.stop_reason == "tool_use"
    first, made = reply.tool_calls
    assert first == ToolCall(id="c1", name="search_web", arguments_json='{"query": "x"}')
    results = [
        ToolResult(call_id=c.id, name=c.name, content=w, is_error=bad)
        for c, w, bad in ((first, "found", False), (made, "down", True))
    ]
    contents = sent(
        [Message.user("Hi"), reply.message, Message.tool(results[0]), Message.tool(results[1]),
         Message.user("And?")]
    )  # fmt: skip
    model, answered, after = contents[1:]
    assert model["parts"][:2] == [{"text": "Let me look."}, SIGNED]
    assert model["parts"][2]["functionCall"]["id"] == made.id  # so that the result has its call
    # Both results in one turn, apart from what is said next.
    assert [p["functionResponse"]["response"] for p in answered["parts"]] == [
        {"output": "found"},
        {"error": "down"},
    ]
    assert after == {"role": "user", "parts": [{"text": "And?"}]}


def test_a_chat_begun_on_another_model_goes_on_here() -> None:
    calls = tuple(ToolCall(id=f"t{n}", name="search_web", arguments_json="{}") for n in (1, 2))
    other = Message(
        role="assistant",
        parts=(NativePart(provider="openai", payload={"output": []}), TextPart(text="Hm"), *calls),
    )
    broken = ToolCall(id="t3", name="search_web", arguments_json="{oops")
    parts = sent([Message.user("Hi"), other, Message.assistant(tool_calls=(broken,))])[1]["parts"]
    assert parts[0] == {"text": "Hm"}
    assert [p.get("thoughtSignature") for p in parts[1:]] == [NOT_SIGNED, None]
    args = sent([Message.assistant(tool_calls=(broken,))])[0]["parts"][0]["functionCall"]["args"]
    assert args == {"invalid_arguments_json": "{oops"}


def test_images_and_later_notes_keep_their_place() -> None:
    picture = ImagePart(
        id="img_0123456789abcdef", media_type="image/png", width=2, height=2, data="aGk="
    )
    shown = ToolResult(call_id="c1", name="look", content="A page", images=(picture,))
    contents = sent(
        [
            Message.system("One."),
            Message(role="user", parts=(TextPart(text="See"), picture)),
            Message.assistant(tool_calls=(ToolCall(id="c1", name="look", arguments_json="{}"),)),
            Message.tool(shown),
            Message.system("It is late."),
        ]
    )
    inline = {"mimeType": "image/png", "data": "aGk="}
    assert contents[0]["parts"] == [{"text": "See"}, {"inlineData": inline}]
    result = contents[2]["parts"][0]["functionResponse"]
    assert result["response"] == {"output": "A page", "images": [{"$ref": "image_1"}]}
    assert result["parts"] == [{"inlineData": {**inline, "displayName": "image_1"}}]
    assert "It is late." in contents[3]["parts"][0]["text"]
    with pytest.raises(ValueError, match="not attached"):
        sent([Message(role="user", parts=(picture.model_copy(update={"data": None}),))])


def test_a_schema_keeps_what_gemini_reads() -> None:
    schema = {
        "type": "object",
        "title": "T",
        "$defs": {"pattern": {"type": "string", "pattern": "^a"}},
        "properties": {
            "default": {"$ref": "#/$defs/pattern", "default": "a"},  # a field with that name
            "kind": {"const": "x"},
            "many": {"type": "array", "items": {"type": "string", "maxLength": 3}, "maxItems": 2},
            "maybe": {"anyOf": [{"type": "integer", "exclusiveMinimum": 0}, {"type": "null"}]},
        },
        "required": ["kind"],
        "additionalProperties": False,
    }
    assert schema_of(schema) == {
        "type": "object",
        "title": "T",
        "$defs": {"pattern": {"type": "string"}},
        "properties": {
            "default": {"$ref": "#/$defs/pattern"},
            "kind": {"enum": ["x"]},
            "many": {"type": "array", "items": {"type": "string"}, "maxItems": 2},
            "maybe": {"anyOf": [{"type": "integer"}, {"type": "null"}]},
        },
        "required": ["kind"],
        "additionalProperties": False,
    }


@pytest.mark.parametrize(
    ("finish", "stop"),
    [
        ("MAX_TOKENS", "max_tokens"),
        ("CONTINUATION", "max_tokens"),
        ("SAFETY", "refusal"),
        ("MALFORMED_FUNCTION_CALL", "other"),
    ],
)
async def test_why_it_stopped(finish: str, stop: str) -> None:
    reply = await brain(answers(chunk({"text": "Hm"}, finish=finish))).chat(
        [Message.user("Hi")], max_output_tokens=5
    )
    assert reply.stop_reason == stop


async def test_a_refused_message_is_a_refusal_and_leaves_nothing_behind() -> None:
    reply = await brain(answers({"promptFeedback": {"blockReason": "SAFETY"}})).chat(
        [Message.user("Hi")], max_output_tokens=5
    )
    assert reply.stop_reason == "refusal"
    assert sent([Message.user("Hi"), reply.message, Message.user("Ok")]) == [
        {"role": "user", "parts": [{"text": "Hi"}, {"text": "Ok"}]}
    ]


async def test_a_reply_that_never_came_is_a_failure_not_silence() -> None:
    """A tool call that Gemini wrote wrongly comes back as this reason, with nothing in it."""
    empty = {"candidates": [{"content": {}, "finishReason": "MALFORMED_FUNCTION_CALL"}]}
    with pytest.raises(ProviderServerError, match="MALFORMED_FUNCTION_CALL"):
        await brain(answers(empty)).chat([Message.user("Hi")], max_output_tokens=5)


def billing(status: int, state: str, metric: str = "") -> Handler:
    details = [{"@type": "google.rpc.QuotaFailure", "violations": [{"quotaMetric": metric}]}]
    error = {"code": status, "status": state, "message": "Long words.", "details": details}
    return lambda _r: httpx2.Response(status, json={"error": error})


FREE = "generativelanguage.googleapis.com/generate_content_free_tier_requests"


@pytest.mark.parametrize(
    ("handler", "kind", "words"),
    [
        (billing(402, "RESOURCE_EXHAUSTED"), KeyAdviceError, "credit .* used up.* Billing"),
        (billing(400, "FAILED_PRECONDITION"), KeyAdviceError, "no free keys in this country"),
        (billing(429, "RESOURCE_EXHAUSTED", FREE), RateLimitError, "free Gemini key .*/model"),
        (billing(429, "RESOURCE_EXHAUSTED", "paid_requests"), RateLimitError, "HTTP 429: Long"),
    ],
)
async def test_what_money_stops_is_said_with_what_to_do(
    handler: Handler, kind: type[BrainError], words: str
) -> None:
    with pytest.raises(kind, match=words):
        await brain(handler).chat([Message.user("Hi")], max_output_tokens=5)


def refusal(status: int, reason: str | None = None) -> Handler:
    details = [{"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": reason}]
    error = {"code": status, "message": "No.", "details": details if reason else []}
    return lambda _r: httpx2.Response(status, json={"error": error})


@pytest.mark.parametrize(
    ("handler", "kind"),
    [
        (refusal(400, "API_KEY_INVALID"), AuthError),
        (refusal(400), BadRequestError),
        (refusal(403), AuthError),
        (refusal(429), RateLimitError),
        (refusal(503), ProviderServerError),
        (refusal(504), ProviderTimeoutError),
        (lambda _r: httpx2.Response(502, text="<html>"), ProviderServerError),
        (answers({"error": {"code": 503, "message": "Busy"}}), ProviderServerError),
        (answers(chunk({"text": "cut"})), ProviderServerError),
        (lambda _r: httpx2.Response(200, text="data: {oops\n\n"), ProviderServerError),
    ],
)
async def test_every_failure_is_one_of_enzos(handler: Handler, kind: type[BrainError]) -> None:
    with pytest.raises(kind) as failed:
        await brain(handler).chat([Message.user("Hi")], max_output_tokens=5)
    assert KEY not in str(failed.value)


@pytest.mark.parametrize("before", ["", "x" * 480], ids=["whole", "cut in the key"])
async def test_a_refusal_that_names_the_key_is_told_without_it(before: str) -> None:
    """Google's words for a suspended key name it, and a refusal is shown in the chat."""
    words = f"{before}Consumer 'api_key:{KEY}' has been suspended."
    error = {"error": {"code": 403, "message": words}}

    def refused(_request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(403, json=error)

    hi = [Message.user("Hi")]
    for call in (
        brain(refused).chat(hi, max_output_tokens=5),
        brain(answers(error)).chat(hi, max_output_tokens=5),  # after the reply began
        brain(refused).count_tokens(hi),
    ):
        with pytest.raises(AuthError, match="Consumer 'api_key:") as failed:
            await call
        assert "api_key:t" not in str(failed.value)


@pytest.mark.parametrize(
    ("raised", "kind"),
    [
        (httpx2.ConnectError("no route"), ProviderConnectionError),
        (httpx2.ReadTimeout("slow"), ProviderTimeoutError),
    ],
)
async def test_no_network(raised: Exception, kind: type[BrainError]) -> None:
    def handler(_request: httpx2.Request) -> httpx2.Response:
        raise raised

    with pytest.raises(kind):
        await brain(handler).chat([Message.user("Hi")], max_output_tokens=5)


async def test_the_key_never_follows_a_redirect_to_another_site() -> None:
    asked: list[str] = []

    def moved(request: httpx2.Request) -> httpx2.Response:
        asked.append(request.url.host)
        return httpx2.Response(307, headers={"location": "https://elsewhere.example/"})

    # As the app's own client is made: it follows redirects, and sends this header along.
    http = httpx2.AsyncClient(transport=httpx2.MockTransport(moved), follow_redirects=True)
    gemini = GeminiBrain(model=MODEL, api_key=KEY, client=http)
    hi = [Message.user("Hi")]
    calls = (gemini.chat(hi, max_output_tokens=5), gemini.count_tokens(hi), gemini.check())
    for call in calls:
        with pytest.raises(BrainError):
            await call
    assert asked == ["generativelanguage.googleapis.com"] * 3


async def test_counts_the_whole_prompt_and_embeds_nothing() -> None:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(json.loads(request.content))
        return httpx2.Response(200, json={"totalTokens": 77})

    gemini = brain(handler)
    count = await gemini.count_tokens([Message.system("S"), Message.user("Hi")], tools=[SPEC])
    assert count == 77
    whole = seen[0]["generateContentRequest"]
    assert whole["model"] == f"models/{MODEL}"
    assert {"contents", "systemInstruction", "tools"} <= whole.keys()
    assert whole["store"] is False
    with pytest.raises(UnsupportedCapabilityError):
        await gemini.embed(["x"])
    with pytest.raises(ValueError, match="at least one tool"):
        gemini.build_request([Message.user("Hi")], (), "required", 5)


async def test_a_brains_file_can_name_it_and_its_key_is_checked() -> None:
    cfg = BrainConfig(
        api="gemini", model=MODEL, api_key_env="GEMINI_API_KEY", tier="fast", effort="minimal"
    )
    assert cfg.provider_name == "gemini"
    built = build_brain(cfg, env={"GEMINI_API_KEY": KEY})
    assert isinstance(built, GeminiBrain)
    with pytest.raises(ValueError, match="gemini effort"):
        BrainConfig.model_validate({**cfg.model_dump(), "effort": "max"})
    http = httpx2.AsyncClient(
        transport=httpx2.MockTransport(lambda _r: httpx2.Response(200, json={"models": []}))
    )
    await check_api_key(cfg, KEY, http_client=http)
    bad = httpx2.AsyncClient(transport=httpx2.MockTransport(refusal(400, "API_KEY_INVALID")))
    with pytest.raises(AuthError):
        await check_api_key(cfg, KEY, http_client=bad)
