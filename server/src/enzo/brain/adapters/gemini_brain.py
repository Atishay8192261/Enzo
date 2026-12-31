"""Gemini adapter on Google's Generate Content API, over plain HTTP (spec §1.3.1, §1.3.2).

Google's SDK would be one more large dependency for one POST and one stream, so there is none.

Stateless like the others: Enzo owns the history. A reply's parts go back exactly as they came,
with their thought signatures: Gemini refuses a tool loop without them (Google's "Thought
signatures" page, read 2026-12-24).
"""

import json
import time
import uuid
from collections.abc import AsyncIterator, Iterator, Mapping, Sequence
from contextlib import contextmanager
from typing import Any

import httpx2

from enzo import __version__
from enzo.brain.errors import (
    AuthError,
    BadRequestError,
    BrainError,
    KeyAdviceError,
    ProviderConnectionError,
    ProviderServerError,
    ProviderTimeoutError,
    RateLimitError,
    UnsupportedCapabilityError,
)
from enzo.brain.models import (
    BrainResponse,
    Capabilities,
    ImagePart,
    Message,
    NativePart,
    Part,
    StopReason,
    StreamDone,
    StreamEvent,
    TextDelta,
    TextPart,
    ToolCall,
    ToolChoice,
    ToolResult,
    ToolSpec,
    Usage,
)
from enzo.redact import redact

PROVIDER = "gemini"
BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
#: Google's own placeholder for a call that another model made: there is no signature to return.
NOT_SIGNED = "skip_thought_signature_validator"
#: What Google's refusals about billing mean ("API errors" and "Billing", read 2026-12-24).
NO_CREDIT = "The credit on this Gemini key is used up. Add some in Google AI Studio, under Billing."
NO_FREE_KEYS_HERE = "Google has no free keys in this country. Turn on billing in Google AI Studio."
FREE_KEY = (
    "This free Gemini key can't do more on this model now. Turn on billing in Google AI Studio, "
    "or pick another model with /model."
)
_KINDS: dict[int, type[BrainError]] = {
    408: ProviderTimeoutError,
    429: RateLimitError,
    504: ProviderTimeoutError,
}
_MODES = {"auto": "AUTO", "required": "ANY", "none": "NONE"}
_STOPS: dict[str, StopReason] = {
    "STOP": "end_turn",
    "MAX_TOKENS": "max_tokens",
    "CONTINUATION": "max_tokens",
    "SAFETY": "refusal",
    "RECITATION": "refusal",
    "BLOCKLIST": "refusal",
    "PROHIBITED_CONTENT": "refusal",
    "SPII": "refusal",
    "ESCALATION": "refusal",
}
#: JSON Schema keywords that hold a schema, a list of them, or a map of names to them.
_ONE, _LIST, _MAP = ("items",), ("anyOf", "oneOf", "prefixItems"), ("properties", "$defs")
#: The rest of what Gemini reads. Enzo checks every call against the whole schema itself (spec
#: §4.2), so what is left out (a pattern, a longest text) only costs a corrected call.
_KEPT = frozenset(
    ("$ref", "type", "format", "title", "description", "enum", "minItems", "maxItems", "minimum",
     "maximum", "required", "additionalProperties")
)  # fmt: skip


class GeminiBrain:
    """A Gemini model behind Enzo's ``BrainProvider`` interface."""

    def __init__(
        self,
        *,
        model: str,
        api_key: str,
        client: httpx2.AsyncClient,
        base_url: str | None = None,
        thinking_level: str | None = None,
        provider: str = PROVIDER,
    ) -> None:
        self._model = model
        self._client = client
        self._base = (base_url or BASE_URL).rstrip("/")
        # In a header, never in the address: addresses end up in logs. A redirect would take this
        # header along to another site, so no call follows one. Google also asks an app to say
        # which one it is ("Partner integrations", read 2026-12-24).
        self._headers = {
            "x-goog-api-key": api_key,
            "x-goog-api-client": f"enzo-agent/{__version__}",
        }
        self._thinking_level = thinking_level
        self._provider = provider

    @property
    def provider(self) -> str:
        return self._provider

    @property
    def model(self) -> str:
        return self._model

    @property
    def capabilities(self) -> Capabilities:
        return Capabilities(
            tool_calling="native",
            forced_tool_choice=True,
            streaming=True,
            token_counting="exact",  # noqa: S106 - not a password
            embeddings=False,
        )

    async def chat(
        self,
        messages: Sequence[Message],
        *,
        tools: Sequence[ToolSpec] = (),
        tool_choice: ToolChoice = "auto",
        max_output_tokens: int,
    ) -> BrainResponse:
        async for event in self.stream(
            messages, tools=tools, tool_choice=tool_choice, max_output_tokens=max_output_tokens
        ):
            if isinstance(event, StreamDone):
                return event.response
        msg = "stream ended without a final response"
        raise ProviderServerError(msg, provider=self._provider, model=self._model)

    async def stream(
        self,
        messages: Sequence[Message],
        *,
        tools: Sequence[ToolSpec] = (),
        tool_choice: ToolChoice = "auto",
        max_output_tokens: int,
    ) -> AsyncIterator[StreamEvent]:
        request = self.build_request(messages, tools, tool_choice, max_output_tokens)
        started = time.perf_counter()
        reply = _Reply(self._model)
        url = f"{self._base}/models/{self._model}:streamGenerateContent"
        with mapped_errors(self._provider, self._model):
            async with self._client.stream(
                "POST",
                url,
                params={"alt": "sse"},
                json=request,
                headers=self._headers,
                follow_redirects=False,
            ) as wire:
                if wire.status_code != 200:
                    raise self._refused(wire.status_code, await wire.aread())
                async for line in wire.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    chunk = json.loads(line[5:])
                    if isinstance(chunk.get("error"), dict):  # it broke after it began
                        error = chunk["error"]
                        raise self._refused(int(error.get("code") or 500), line[5:].encode())
                    for text in reply.add(chunk):
                        yield TextDelta(text=text)
        if reply.finish is None:
            msg = "stream ended without a finish reason"
            raise ProviderServerError(msg, provider=self._provider, model=self._model)
        if not reply.parts and reply.finish not in _STOPS:
            # Such as a tool call it wrote wrongly: there is nothing to show or to run.
            msg = f"Gemini stopped with no reply ({reply.finish})"
            raise ProviderServerError(msg, provider=self._provider, model=self._model)
        latency_ms = (time.perf_counter() - started) * 1000
        yield StreamDone(response=reply.response(self._provider, latency_ms))

    async def count_tokens(
        self, messages: Sequence[Message], *, tools: Sequence[ToolSpec] = ()
    ) -> int:
        whole = {"model": f"models/{self._model}", **self._prompt(messages, tools)}
        url = f"{self._base}/models/{self._model}:countTokens"
        with mapped_errors(self._provider, self._model):
            response = await self._client.post(
                url,
                json={"generateContentRequest": whole},
                headers=self._headers,
                follow_redirects=False,
            )
        if response.status_code != 200:
            raise self._refused(response.status_code, response.content)
        return int(response.json()["totalTokens"])

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        msg = "no embedding model configured for this brain"
        raise UnsupportedCapabilityError(msg, provider=self._provider, model=self._model)

    async def check(self) -> None:
        """The key is accepted: lists one model, which costs nothing."""
        with mapped_errors(self._provider, self._model):
            response = await self._client.get(
                f"{self._base}/models",
                params={"pageSize": 1},
                headers=self._headers,
                follow_redirects=False,
            )
        if response.status_code != 200:
            raise self._refused(response.status_code, response.content)

    def build_request(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec],
        tool_choice: ToolChoice,
        max_output_tokens: int,
    ) -> dict[str, Any]:
        """Canonical request → Generate Content fields. Pure, so tested without a network."""
        settings: dict[str, Any] = {"maxOutputTokens": max_output_tokens}
        if self._thinking_level:
            settings["thinkingConfig"] = {"thinkingLevel": self._thinking_level}
        request = {**self._prompt(messages, tools), "generationConfig": settings}
        if tools:
            request["toolConfig"] = {"functionCallingConfig": {"mode": _MODES[tool_choice]}}
        elif tool_choice == "required":
            msg = "tool_choice='required' needs at least one tool"
            raise ValueError(msg)
        return request

    def _prompt(self, messages: Sequence[Message], tools: Sequence[ToolSpec]) -> dict[str, Any]:
        system, contents = to_wire_contents(messages, self._provider)
        # Google keeps every request of a new paid project for 55 days unless told not to (its
        # release notes of 2026-10-26; "Logs and datasets", read 2026-12-24). A count holds the
        # whole chat too.
        prompt: dict[str, Any] = {"contents": contents, "store": False}
        if system:
            prompt["systemInstruction"] = {"parts": [{"text": system}]}
        offered = [to_wire_tool(t) for t in tools if t.loaded is not False]
        if offered:
            prompt["tools"] = [{"functionDeclarations": offered}]
        return prompt

    def _refused(self, status: int, body: bytes) -> BrainError:
        """Google says why in ``error``. A wrong key is a 400 there, told only by its reason."""
        try:
            error = json.loads(body)["error"]
            words = str(error.get("message") or "no details")
            reasons = {d.get("reason") for d in error.get("details") or [] if isinstance(d, dict)}
            state = error.get("status")
        except (ValueError, KeyError, TypeError, AttributeError):
            words, reasons, state = "no details", set(), None
        ctx = {"provider": self._provider, "model": self._model}
        # Google names the key itself in some refusals ("Consumer 'api_key:…' has been suspended"),
        # and these words are shown in the chat. Taken out before the cut, which could leave a part.
        said = f"HTTP {status}: {redact(words, [self._headers['x-goog-api-key']])[:500]}"
        if status == 402:
            return KeyAdviceError(NO_CREDIT, **ctx)
        if status == 400 and state == "FAILED_PRECONDITION":
            return KeyAdviceError(NO_FREE_KEYS_HERE, **ctx)
        if status == 429 and b"free_tier" in body:
            return RateLimitError(FREE_KEY, **ctx)
        if status in (401, 403) or "API_KEY_INVALID" in reasons:
            return AuthError(said, **ctx)
        other = ProviderServerError if status >= 500 else BadRequestError
        return _KINDS.get(status, other)(said, **ctx)


class _Reply:
    """A reply put together from its stream."""

    def __init__(self, model: str) -> None:
        self.model = model
        self.parts: list[dict[str, Any]] = []
        self.finish: str | None = None
        self.usage: dict[str, Any] = {}

    def add(self, chunk: Mapping[str, Any]) -> Iterator[str]:
        """Takes one chunk in; gives the words to show from it."""
        self.model = chunk.get("modelVersion") or self.model
        self.usage = chunk.get("usageMetadata") or self.usage
        if (chunk.get("promptFeedback") or {}).get("blockReason"):
            self.finish = "PROHIBITED_CONTENT"  # no reply comes: the message itself was refused
        for candidate in (chunk.get("candidates") or [])[:1]:
            self.finish = candidate.get("finishReason") or self.finish
            for part in (candidate.get("content") or {}).get("parts") or []:
                self._keep(dict(part))
                if part.get("text") and not part.get("thought"):
                    yield part["text"]

    def _keep(self, part: dict[str, Any]) -> None:
        if part == {"text": ""}:
            return  # Gemini takes no empty part back; one with a signature is not empty
        call = part.get("functionCall")
        if call is not None and not call.get("id"):
            # Its result names this id, so the call must have it too when it goes back.
            part["functionCall"] = {**call, "id": f"call_{uuid.uuid4().hex[:16]}"}
        last = self.parts[-1] if self.parts else None
        if last is not None and set(last) == {"text"} and "text" in part and set(part) == {"text"}:
            last["text"] += part["text"]  # a signed part is never joined to another
        else:
            self.parts.append(part)

    def response(self, provider: str, latency_ms: float) -> BrainResponse:
        parts: list[Part] = [NativePart(provider=provider, payload={"parts": self.parts})]
        for p in self.parts:
            if p.get("text") and not p.get("thought"):
                parts.append(TextPart(text=p["text"]))
            elif call := p.get("functionCall"):
                arguments = json.dumps(call.get("args") or {})
                parts.append(ToolCall(id=call["id"], name=call["name"], arguments_json=arguments))
        called = any(isinstance(p, ToolCall) for p in parts)
        stop = _STOPS.get(self.finish or "", "other")
        return BrainResponse(
            provider=provider,
            model=self.model,
            message=Message(role="assistant", parts=tuple(parts)),
            stop_reason="tool_use" if called and stop == "end_turn" else stop,
            usage=_usage(self.usage),
            latency_ms=latency_ms,
        )


def _usage(sent: Mapping[str, Any]) -> Usage:
    """Google counts thinking apart from the reply, and bills both as output."""
    prompt = (sent.get("promptTokenCount") or 0) + (sent.get("toolUsePromptTokenCount") or 0)
    return Usage(
        input_tokens=prompt,
        output_tokens=(sent.get("candidatesTokenCount") or 0)
        + (sent.get("thoughtsTokenCount") or 0),
        cached_input_tokens=min(sent.get("cachedContentTokenCount") or 0, prompt),
    )


def to_wire_contents(
    messages: Sequence[Message], provider: str
) -> tuple[str, list[dict[str, Any]]]:
    """Leading system messages become the system instruction. A later one keeps its place, as a
    note in the user's turn: Gemini has no role for it, and moving it up would rewrite the start
    of the prompt, which its cache is for."""
    system: list[str] = []
    contents: list[dict[str, Any]] = []
    for message in messages:
        if message.role == "system":
            if contents:
                _append(contents, "user", [{"text": f"[Note from Enzo]\n{message.text}"}])
            else:
                system.append(message.text)
        elif message.role == "user":
            said = [_image(p) if isinstance(p, ImagePart) else _text(p) for p in message.parts]
            _append(contents, "user", said)
        elif message.role == "assistant":
            if parts := _assistant_parts(message, provider):
                contents.append({"role": "model", "parts": parts})
        else:
            results = [_result(r) for r in message.parts if isinstance(r, ToolResult)]
            _append(contents, "user", results, results=True)
    return "\n\n".join(system), contents


def _append(
    contents: list[dict[str, Any]], role: str, parts: list[dict[str, Any]], *, results: bool = False
) -> None:
    """All the results of one reply's calls stand together, and apart from anything said."""
    last = contents[-1] if contents else None
    if last and last["role"] == role and ("functionResponse" in last["parts"][-1]) == results:
        last["parts"] += parts
    else:
        contents.append({"role": role, "parts": parts})


def _text(part: Part) -> dict[str, Any]:
    return {"text": part.text if isinstance(part, TextPart) else ""}


def _image(image: ImagePart, name: str | None = None) -> dict[str, Any]:
    if image.data is None:  # the router fills in each brain's copy just before the call
        msg = f"image {image.id} was not attached before the call"
        raise ValueError(msg)
    data = {"mimeType": image.media_type, "data": image.data}
    return {"inlineData": data if name is None else {**data, "displayName": name}}


def _result(result: ToolResult) -> dict[str, Any]:
    response: dict[str, Any] = {"error" if result.is_error else "output": result.content}
    out: dict[str, Any] = {"id": result.call_id, "name": result.name, "response": response}
    if result.images:
        names = [f"image_{n}" for n in range(1, len(result.images) + 1)]
        response["images"] = [{"$ref": n} for n in names]
        out["parts"] = [_image(i, n) for i, n in zip(result.images, names, strict=True)]
    return {"functionResponse": out}


def _assistant_parts(message: Message, provider: str) -> list[dict[str, Any]]:
    native = message.native(provider)
    if native is not None:
        replayed: list[dict[str, Any]] = native.payload["parts"]
        return replayed
    parts: list[dict[str, Any]] = []
    signed = False
    for p in message.parts:
        if isinstance(p, TextPart) and p.text:
            parts.append({"text": p.text})
        elif isinstance(p, ToolCall):
            part: dict[str, Any] = {
                "functionCall": {"id": p.id, "name": p.name, "args": _arguments(p.arguments_json)}
            }
            if not signed:  # only the first of several calls carries one
                part["thoughtSignature"], signed = NOT_SIGNED, True
            parts.append(part)
    return parts


def _arguments(arguments_json: str) -> dict[str, Any]:
    try:
        found = json.loads(arguments_json)
    except json.JSONDecodeError:
        found = None
    return found if isinstance(found, dict) else {"invalid_arguments_json": arguments_json}


def to_wire_tool(spec: ToolSpec) -> dict[str, Any]:
    return {
        "name": spec.name,
        "description": spec.description,
        "parametersJsonSchema": schema_of(spec.parameters),
    }


def schema_of(schema: Mapping[str, Any]) -> dict[str, Any]:
    """The part of a JSON Schema that Gemini reads."""
    out: dict[str, Any] = {}
    for key, value in schema.items():
        if key in _MAP and isinstance(value, dict):
            out[key] = {n: _inner(v) for n, v in value.items()}
        elif key in _LIST and isinstance(value, list):
            out[key] = [_inner(v) for v in value]
        elif key in _ONE or (key == "additionalProperties" and isinstance(value, dict)):
            out[key] = _inner(value)
        elif key == "const":
            out["enum"] = [value]
        elif key in _KEPT:
            out[key] = value
    return out


def _inner(schema: object) -> object:
    return schema_of(schema) if isinstance(schema, dict) else schema


@contextmanager
def mapped_errors(provider: str, model: str) -> Iterator[None]:
    """Map every network failure onto one canonical error."""
    ctx = {"provider": provider, "model": model}
    try:
        yield
    except httpx2.TimeoutException as exc:
        raise ProviderTimeoutError(f"Gemini did not answer in time ({_kind(exc)})", **ctx) from exc
    except httpx2.HTTPError as exc:
        raise ProviderConnectionError(f"could not reach Gemini ({_kind(exc)})", **ctx) from exc
    except json.JSONDecodeError as exc:
        raise ProviderServerError("Gemini sent something unreadable", **ctx) from exc


def _kind(exc: Exception) -> str:
    return type(exc).__name__
