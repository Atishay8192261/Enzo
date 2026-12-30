"""GPT adapter on the official ``openai`` SDK, using the Responses API (spec §1.3.1, §1.3.2).

Stateless by design: ``store=False``, Enzo owns the history and replays every output item, including
encrypted reasoning, in its original order (OpenAI's guidance for tool loops with reasoning models).
"""

import json
import logging
import time
from collections.abc import AsyncIterator, Collection, Iterator, Sequence
from contextlib import contextmanager
from typing import Any, Literal

import openai
from openai.types.responses import (
    Response as WireResponse,
)
from openai.types.responses import (
    ResponseCompletedEvent,
    ResponseErrorEvent,
    ResponseFailedEvent,
    ResponseIncompleteEvent,
    ResponseOutputItem,
    ResponseOutputItemDoneEvent,
    ResponseStreamEvent,
    ResponseTextDeltaEvent,
)

from enzo.brain.adapters.asked_wait import with_wait
from enzo.brain.adapters.call_ids import CallIds
from enzo.brain.errors import (
    AuthError,
    BadRequestError,
    BrainError,
    ProviderConnectionError,
    ProviderServerError,
    ProviderTimeoutError,
    RateLimitError,
    UnsupportedCapabilityError,
    UsedUpError,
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
    cacheable,
)
from enzo.brain.tokens import estimate_tokens

log = logging.getLogger(__name__)

PROVIDER = "openai"
#: A ChatGPT plan sign-in takes function tools only inside a namespace (OpenAI's SIWC docs).
NAMESPACE = "enzo"
#: The code of a key with no credit left.
USED_UP = "insufficient_quota"
USAGE_URL = "https://chatgpt.com/settings/usage"
#: ChatGPT plan errors, in words a user can act on (developers.openai.com/siwc, read 2026-11-18).
PLAN_LIMIT = (
    "Your ChatGPT plan's usage limit for Enzo is reached. Review or raise it at " + USAGE_URL
)
_PLAN_ERRORS: dict[str, tuple[type[BrainError], str]] = {
    "subscription_sharing_usage_limit_exceeded": (UsedUpError, PLAN_LIMIT),
    "subscription_sharing_usage_unavailable": (
        ProviderServerError,
        "ChatGPT could not check your plan's usage right now.",
    ),
    "subscription_sharing_user_unavailable": (
        ProviderServerError,
        "ChatGPT could not look up your account right now.",
    ),
    "subscription_sharing_user_not_eligible": (
        AuthError,
        "This ChatGPT account or workspace can't use its plan in Enzo. "
        "Use an API key instead: /login openai",
    ),
    "subscription_sharing_invalid_user": (
        AuthError,
        "ChatGPT did not accept your sign-in. Sign in again: /login chatgpt",
    ),
}


class OpenAIBrain:
    """A GPT model behind Enzo's ``BrainProvider`` interface."""

    def __init__(  # noqa: PLR0913 - keyword-only settings from brains.toml
        self,
        *,
        model: str,
        client: openai.AsyncOpenAI | None = None,
        reasoning_effort: str | None = None,
        embedding_model: str | None = None,
        forced_tool_choice: bool = True,
        provider: str = PROVIDER,
        plan: bool = False,
        cache_off: bool = False,
        tool_search: bool = False,
        late_tools: bool = False,
    ) -> None:
        # The SDK retries 429/5xx by default, unseen; the router does it, on record (ADR 0139).
        self._client = (client or openai.AsyncOpenAI()).with_options(max_retries=0)
        self._model = model
        self._reasoning_effort = reasoning_effort
        #: Hidden thinking this account cannot open.
        self._unread: set[str] = set()
        self._embedding_model = embedding_model
        self._forced_tool_choice = forced_tool_choice
        self._provider = provider
        #: Signed in with ChatGPT: the plan pays, and OpenAI's plan-route rules apply (ADR 0013).
        self._plan = plan
        #: It can skip the prompt cache for one request (GPT-5.6 and later; ADR 0080 #9).
        self._cache_off = cache_off
        #: Toolboxes load through a client-run ``tool_search`` (GPT-5.4 and later; ADR 0040 #7).
        #: Not on the plan route, whose tools sit in one namespace.
        self._tool_search = tool_search and not plan
        #: Loaded tools join the chat where they were loaded (ADR 0134).
        self._late_tools = late_tools and not self._tool_search

    @property
    def billing(self) -> Literal["usage", "plan"]:
        """Who pays: the user's ChatGPT plan when signed in with it, else per-token usage."""
        return "plan" if self._plan else "usage"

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
            forced_tool_choice=self._forced_tool_choice,
            streaming=True,
            token_counting="exact" if self._exact_count else "estimate",
            embeddings=self._embedding_model is not None,
            tool_search=self._tool_search,
        )

    @property
    def _exact_count(self) -> bool:
        """OpenAI's ``input_tokens`` endpoint serves API keys. A ChatGPT plan sign-in has no
        counting endpoint, and xAI's and Moonshot's are unverified: those get the estimate."""
        return self._provider == PROVIDER and not self._plan

    async def chat(
        self,
        messages: Sequence[Message],
        *,
        tools: Sequence[ToolSpec] = (),
        tool_choice: ToolChoice = "auto",
        max_output_tokens: int,
    ) -> BrainResponse:
        done: StreamDone | None = None
        async for event in self.stream(
            messages, tools=tools, tool_choice=tool_choice, max_output_tokens=max_output_tokens
        ):
            if isinstance(event, StreamDone):
                done = event
        if done is None:
            msg = "stream ended without a final response"
            raise ProviderServerError(msg, provider=self._provider, model=self._model)
        return done.response

    async def stream(
        self,
        messages: Sequence[Message],
        *,
        tools: Sequence[ToolSpec] = (),
        tool_choice: ToolChoice = "auto",
        max_output_tokens: int,
    ) -> AsyncIterator[StreamEvent]:
        started = time.perf_counter()
        final: WireResponse | None = None
        done_items: dict[int, ResponseOutputItem] = {}
        # Raw events, not the ``responses.stream()`` helper: the helper wraps items in "parsed"
        # types that add fields the API never sent (breaking exact replay), and its
        # get_final_response() raises on a normal max-token stop ("incomplete"). Both verified.
        with mapped_errors(self._provider, self._model, plan=self._plan):
            wire = await self._answering(messages, tools, tool_choice, max_output_tokens)
            async with wire:
                async for event in wire:
                    if isinstance(event, ResponseTextDeltaEvent):
                        yield TextDelta(text=event.delta)
                    elif isinstance(event, ResponseOutputItemDoneEvent):
                        done_items[event.output_index] = event.item
                    elif isinstance(
                        event,
                        ResponseCompletedEvent | ResponseIncompleteEvent | ResponseFailedEvent,
                    ):
                        final = event.response
                    elif isinstance(event, ResponseErrorEvent):
                        msg = f"stream error {event.code}: {event.message}"
                        raise _inside(event.code)(msg, provider=self._provider, model=self._model)
        if final is None:
            msg = "stream ended without a terminal response event"
            raise ProviderServerError(msg, provider=self._provider, model=self._model)
        if not final.output and done_items:
            # The terminal event may omit output; recover the finished items, as the SDK does.
            final = final.model_copy(update={"output": [done_items[i] for i in sorted(done_items)]})
        if final.status == "failed":
            error = final.error
            known = _PLAN_ERRORS.get(str(error.code)) if self._plan and error else None
            if known is not None:  # e.g. the plan's limit, reached after streaming began
                kind, message = known
                raise kind(message, provider=self._provider, model=self._model)
            detail = f"{error.code}: {error.message}" if error else "no error details"
            msg = f"response failed ({detail})"
            failure = _inside(error.code if error else None)
            raise failure(msg, provider=self._provider, model=self._model)
        latency_ms = (time.perf_counter() - started) * 1000
        response = from_wire(final, latency_ms, self._provider, search=self._search(tools))
        if self._plan:
            response = response.model_copy(update={"billing": "plan"})
        yield StreamDone(response=response)

    async def _answering(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec],
        tool_choice: ToolChoice,
        max_output_tokens: int,
    ) -> openai.AsyncStream[ResponseStreamEvent]:
        """The reply as it comes. If OpenAI refuses tools added in the chat, before it answers
        anything, the same request goes once with them in the list; if that works, so does every
        later one. Hidden thinking it cannot open (made under another account) is left out from
        then on: what those replies said and did stays."""
        request = self.build_request(messages, tools, tool_choice, max_output_tokens)
        try:
            first: openai.AsyncStream[ResponseStreamEvent] = await self._client.responses.create(
                **request, stream=True
            )
        except openai.BadRequestError as exc:
            if _cannot_open(exc) and (locked := self._locked(messages)):
                self._unread |= locked
                log.warning("openai.thinking_left_out", extra={"model": self._model})
                return await self._answering(messages, tools, tool_choice, max_output_tokens)
            if not self._late(messages, tools):
                raise
            self._late_tools = False
        else:
            return first
        try:
            request = self.build_request(messages, tools, tool_choice, max_output_tokens)
            again: openai.AsyncStream[ResponseStreamEvent] = await self._client.responses.create(
                **request, stream=True
            )
        except openai.APIError:
            self._late_tools = True
            raise
        log.warning("openai.late_tools_refused", extra={"model": self._model})
        return again

    async def count_tokens(
        self, messages: Sequence[Message], *, tools: Sequence[ToolSpec] = ()
    ) -> int:
        if not self._exact_count:  # labelled "estimate" in capabilities: never passed as exact
            return estimate_tokens(messages, tools)
        kwargs: dict[str, Any] = {
            "model": self._model,
            "input": to_wire_input(
                messages,
                self._provider,
                search=self._search(tools),
                tools=tools,
                late=self._late(messages, tools),
                unread=self._unread,
            ),
        }
        if tools:
            kwargs["tools"] = self._wire_tools(tools, self._late(messages, tools))
        with mapped_errors(self._provider, self._model):
            result = await self._client.responses.input_tokens.count(**kwargs)
        return result.input_tokens

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if self._embedding_model is None:
            msg = "no embedding model configured for this brain"
            raise UnsupportedCapabilityError(msg, provider=self._provider, model=self._model)
        with mapped_errors(self._provider, self._embedding_model):
            result = await self._client.embeddings.create(
                model=self._embedding_model, input=list(texts)
            )
        return [item.embedding for item in sorted(result.data, key=lambda d: d.index)]

    def build_request(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec],
        tool_choice: ToolChoice,
        max_output_tokens: int,
    ) -> dict[str, Any]:
        """Canonical request → Responses API parameters. Pure, so it is tested without a network."""
        request: dict[str, Any] = {
            "model": self._model,
            "input": to_wire_input(
                messages,
                self._provider,
                namespace=NAMESPACE if self._plan else None,
                search=self._search(tools),
                tools=tools,
                late=self._late(messages, tools),
                unread=self._unread,
            ),
            "store": False,
        }
        if not self._plan:  # the plan route rejects max_output_tokens (SIWC preview limits)
            request["max_output_tokens"] = max_output_tokens
        if tools:
            wire_tools = self._wire_tools(tools, self._late(messages, tools))
            request["tools"] = (
                [
                    {
                        "type": "namespace",
                        "name": NAMESPACE,
                        "description": "Enzo's tools",
                        "tools": wire_tools,
                    }
                ]
                if self._plan
                else wire_tools
            )
            if tool_choice == "required" and not self._forced_tool_choice:
                msg = f"{self._model} is not configured to accept a forced tool call"
                raise UnsupportedCapabilityError(msg, provider=self._provider, model=self._model)
            request["tool_choice"] = tool_choice
        elif tool_choice == "required":
            msg = "tool_choice='required' needs at least one tool"
            raise ValueError(msg)
        if self._reasoning_effort:
            request["reasoning"] = {"effort": self._reasoning_effort}
        if self._cache_off and not cacheable(messages):
            # Explicit mode with no breakpoint caches nothing (GPT-5.6 and later; ADR 0080).
            request["prompt_cache_options"] = {"mode": "explicit"}
        return request

    def _locked(self, messages: Sequence[Message]) -> set[str]:
        """Hidden thinking that would be sent with ``messages``."""
        own = (m.native(self._provider) for m in messages if m.role == "assistant")
        return {t for native in own if native for t in _thinking(native)} - self._unread

    def _search(self, tools: Sequence[ToolSpec]) -> str | None:
        """The tool sent as the client-run ``tool_search`` (``load_tools``), with tool search."""
        return next((t.name for t in tools if t.loads), None) if self._tool_search else None

    def _late(self, messages: Sequence[Message], tools: Sequence[ToolSpec]) -> frozenset[str]:
        """The loaded tools a result in ``messages`` brought in: each is added right there. One
        whose load a summary replaced is in the list again."""
        if not self._late_tools:
            return frozenset()
        brought = {
            name
            for m in messages
            for p in m.parts
            if isinstance(p, ToolResult) and not p.is_error
            for name in p.references
        }
        return frozenset(t.name for t in tools if t.loaded and t.name in brought)

    def _wire_tools(
        self, tools: Sequence[ToolSpec], late: frozenset[str] = frozenset()
    ) -> list[dict[str, Any]]:
        """With tool search: the core tools, and the loading tool as a client-run
        ``tool_search``. Toolbox tools come only in its outputs, so this list never changes
        when a toolbox loads (ADR 0040 #7). Otherwise every tool loaded or core, as functions."""
        if self._search(tools) is None:
            return [to_wire_tool(t) for t in tools if t.loaded is not False and t.name not in late]
        return [_search_tool(t) if t.loads else to_wire_tool(t) for t in tools if t.loaded is None]


def _search_tool(spec: ToolSpec) -> dict[str, Any]:
    return {
        "type": "tool_search",
        "execution": "client",
        "description": spec.description,
        "parameters": spec.parameters,
    }


def to_wire_input(
    messages: Sequence[Message],
    provider: str,
    *,
    namespace: str | None = None,
    search: str | None = None,
    tools: Sequence[ToolSpec] = (),
    late: frozenset[str] = frozenset(),
    unread: Collection[str] = (),
) -> list[dict[str, Any]]:
    """``late``: loaded tools that are added after the result that loaded them.
    ``unread``: hidden thinking this account cannot open; its replies go as plain words and calls.
    ``namespace``: the tool namespace calls belong to, when tools are grouped in one.
    ``search``: the tool sent as a client-run ``tool_search``; its results go back as
    ``tool_search_output`` with the definitions of the ``tools`` they loaded."""
    items: list[dict[str, Any]] = []
    #: Calls made as a tool search (replayed or rendered): their results answer in kind.
    searched: set[str] = set()
    defined = {t.name: t for t in tools}
    added: set[str] = set()
    ids = CallIds()
    for message in messages:
        if message.role == "system":
            # Developer messages keep their position, so mid-conversation instructions append
            # instead of rewriting the prefix (which would drop reasoning on newer models).
            items.append({"role": "developer", "content": message.text})
        elif message.role == "user":
            content: list[dict[str, Any]] = []
            for p in message.parts:
                if isinstance(p, TextPart):
                    content.append({"type": "input_text", "text": p.text})
                elif isinstance(p, ImagePart):
                    content.append(_image_item(p))
            items.append({"role": "user", "content": content})
        elif message.role == "assistant":
            out = _assistant_items(message, provider, ids, namespace, search, late, unread)
            searched.update(str(i["call_id"]) for i in out if i.get("type") == "tool_search_call")
            items.extend(out)
        else:
            for r in message.parts:
                if not isinstance(r, ToolResult):
                    continue
                call_id = ids.result(r.call_id)
                if call_id in searched:
                    items.extend(_search_output(r, call_id, defined))
                    continue
                # The Responses API has no error flag on outputs, so say it in the text.
                text = f"Error: {r.content}" if r.is_error else r.content
                output: str | list[dict[str, Any]] = (
                    [
                        {"type": "input_text", "text": text},
                        *map(_image_item, r.images),
                    ]
                    if r.images
                    else text
                )
                items.append({"type": "function_call_output", "call_id": call_id, "output": output})
            names = dict.fromkeys(
                n
                for r in message.parts
                if isinstance(r, ToolResult) and not r.is_error
                for n in r.references
                if n in late and n not in added
            )
            if names:  # after all of the reply's results, which stand together
                added.update(names)
                items.append(
                    {
                        "type": "additional_tools",
                        "role": "developer",
                        "tools": [to_wire_tool(defined[n]) for n in names],
                    }
                )
    return items


def _search_output(
    result: ToolResult, call_id: str, defined: dict[str, ToolSpec]
) -> list[dict[str, Any]]:
    """A tool search's answer: the definitions of the tools it loaded, which the model can call
    from then on. A failed load loads none, and says why in a developer note after it."""
    loaded = [] if result.is_error else [defined[n] for n in result.references if n in defined]
    items: list[dict[str, Any]] = [
        {
            "type": "tool_search_output",
            "execution": "client",
            "call_id": result.call_id,
            "status": "completed",
            "tools": [to_wire_tool(t) for t in loaded],
        }
    ]
    if result.is_error:
        items.append({"role": "developer", "content": f"load_tools failed: {result.content}"})
    return items


def _image_item(image: ImagePart) -> dict[str, Any]:
    if image.data is None:  # the router fills in each brain's copy just before the call
        msg = f"image {image.id} was not attached before the call"
        raise ValueError(msg)
    item: dict[str, Any] = {
        "type": "input_image",
        "image_url": f"data:{image.media_type};base64,{image.data}",
    }
    if image.detail is not None:  # from the brain's vision profile
        item["detail"] = image.detail
    return item


def _thinking(native: NativePart) -> list[str]:
    """The hidden thinking in a reply, as OpenAI locked it."""
    return [i["encrypted_content"] for i in native.payload["output"] if i.get("encrypted_content")]


def _cannot_open(exc: openai.BadRequestError) -> bool:
    return exc.code == "invalid_encrypted_content" or "encrypted content" in str(exc).lower()


def _assistant_items(
    message: Message,
    provider: str,
    ids: CallIds,
    namespace: str | None,
    search: str | None,
    late: frozenset[str],
    unread: Collection[str],
) -> list[dict[str, Any]]:
    ids.reply()
    native = message.native(provider)
    if native is not None and unread and any(t in unread for t in _thinking(native)):
        native = None
    if native is not None:
        for own in message.tool_calls:
            ids.own(own.id)
        # Every output item, in order: reasoning (encrypted), messages with their phase, calls.
        output: list[dict[str, Any]] = native.payload["output"]
        return output
    items: list[dict[str, Any]] = []
    for part in message.parts:
        if isinstance(part, TextPart) and part.text:
            items.append(
                {"role": "assistant", "content": [{"type": "output_text", "text": part.text}]}
            )
        elif isinstance(part, ToolCall) and part.name == search:
            items.append(
                {
                    "type": "tool_search_call",
                    "execution": "client",
                    "call_id": ids.call(part.id),
                    "status": "completed",
                    "arguments": _arguments(part.arguments_json),
                }
            )
        elif isinstance(part, ToolCall):
            call = {
                "type": "function_call",
                "call_id": ids.call(part.id),
                "name": part.name,
                "arguments": part.arguments_json,
            }
            bare = namespace is None or part.name in late
            items.append(call if bare else {**call, "namespace": namespace})
    return items


def to_wire_tool(spec: ToolSpec) -> dict[str, Any]:
    # strict=False: Pydantic schemas with optional fields are not strict-mode compatible, and
    # Enzo validates every call itself before running it (spec §4.2).
    return {
        "type": "function",
        "name": spec.name,
        "description": spec.description,
        "parameters": spec.parameters,
        "strict": False,
    }


def _arguments(arguments_json: str) -> object:
    try:
        return json.loads(arguments_json)
    except json.JSONDecodeError:
        return {"invalid_arguments_json": arguments_json}


def from_wire(
    response: WireResponse,
    latency_ms: float,
    provider: str = PROVIDER,
    *,
    search: str | None = None,
) -> BrainResponse:
    """``search``: the tool a client-run ``tool_search`` call is, so the loop runs it."""
    raw = [item.to_dict(mode="json") for item in response.output]
    parts: list[Part] = [NativePart(provider=provider, payload={"output": raw})]
    refused = False
    for item in response.output:
        if item.type == "message":
            for content in item.content:
                if content.type == "output_text":
                    parts.append(TextPart(text=content.text))
                elif content.type == "refusal":
                    refused = True
                    parts.append(TextPart(text=content.refusal))
        elif item.type == "function_call":
            parts.append(ToolCall(id=item.call_id, name=item.name, arguments_json=item.arguments))
        elif (
            item.type == "tool_search_call"
            and item.execution == "client"
            and search is not None
            and item.call_id is not None
        ):
            arguments = json.dumps(item.arguments)
            parts.append(ToolCall(id=item.call_id, name=search, arguments_json=arguments))
    usage = _usage(response)
    return BrainResponse(
        provider=provider,
        model=response.model,
        message=Message(role="assistant", parts=tuple(parts)),
        stop_reason=_stop_reason(
            response, refused=refused, called=any(isinstance(p, ToolCall) for p in parts)
        ),
        usage=usage,
        latency_ms=latency_ms,
    )


def _usage(response: WireResponse) -> Usage:
    """OpenAI-compatible providers may omit detail fields, so every one is optional here."""
    usage = response.usage
    if usage is None:
        return Usage(input_tokens=0, output_tokens=0)
    details = getattr(usage, "input_tokens_details", None)
    cached = getattr(details, "cached_tokens", None) or 0
    writes = getattr(details, "cache_write_tokens", None) or 0
    by_ttl = getattr(details, "cache_write_tokens_details", None)
    breakdown = (
        {
            ttl: n
            for ttl, n in (
                ("30m", getattr(by_ttl, "ttl_30m_tokens", 0)),
                ("12h", getattr(by_ttl, "ttl_12h_tokens", 0)),
            )
            if n
        }
        if by_ttl
        else {}
    )
    return Usage(
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cached_input_tokens=cached,
        cache_write_input_tokens=writes,
        cache_write_breakdown=breakdown,
    )


def _stop_reason(response: WireResponse, *, refused: bool, called: bool) -> StopReason:
    if response.status == "incomplete":
        reason = response.incomplete_details.reason if response.incomplete_details else None
        if reason == "max_output_tokens":
            return "max_tokens"
        return "refusal" if reason == "content_filter" else "other"
    if refused:
        return "refusal"
    if called:
        return "tool_use"
    return "end_turn" if response.status == "completed" else "other"


@contextmanager
def mapped_errors(provider: str, model: str, *, plan: bool = False) -> Iterator[None]:
    """Map every SDK failure onto one canonical error. Most specific first."""
    ctx = {"provider": provider, "model": model}
    try:
        yield
    except openai.APITimeoutError as exc:  # subclass of APIConnectionError: must come first
        raise ProviderTimeoutError(str(exc), **ctx) from exc
    except openai.APIConnectionError as exc:
        raise ProviderConnectionError(str(exc), **ctx) from exc
    except openai.APIStatusError as exc:
        raise status_error(exc, ctx, plan=plan) from exc
    except openai.APIError as exc:  # an error event inside a 200 stream: a code, no HTTP status
        raise (
            (_worded(exc, ctx) if plan else None) or _inside(exc.code, exc.type)(str(exc), **ctx)
        ) from exc


def _inside(code: object, kind: object = None) -> type[BrainError]:
    """What an error inside a reply that had begun is, by its code: there is no HTTP status."""
    if code == USED_UP:
        return UsedUpError
    if code == "rate_limit_exceeded":
        return RateLimitError
    if code in ("context_length_exceeded", "invalid_prompt") or kind == "invalid_request_error":
        return BadRequestError
    return ProviderServerError


def status_error(exc: openai.APIStatusError, ctx: dict[str, str], *, plan: bool) -> BrainError:
    """An HTTP refusal as a canonical error. On a ChatGPT plan, OpenAI's plan error codes and its
    admission refusals (401/403 with only a ``detail``) get words a user can act on."""
    if plan and (worded := _plan_error(exc, ctx)) is not None:
        return worded
    if isinstance(exc, openai.RateLimitError):
        kind = UsedUpError if exc.code == USED_UP else RateLimitError
        return with_wait(kind(str(exc), **ctx), exc.response.headers)
    if isinstance(exc, openai.AuthenticationError | openai.PermissionDeniedError):
        return AuthError(str(exc), **ctx)
    if exc.status_code >= 500:
        return with_wait(ProviderServerError(str(exc), **ctx), exc.response.headers)
    if exc.status_code == 402:  # billing problem: the account cannot use it
        return AuthError(str(exc), **ctx)
    return BadRequestError(str(exc), **ctx)


def _worded(exc: openai.APIError, ctx: dict[str, str]) -> BrainError | None:
    if (known := _PLAN_ERRORS.get(str(exc.code))) is None:
        return None
    kind, message = known
    return kind(message, **ctx)


def _plan_error(exc: openai.APIStatusError, ctx: dict[str, str]) -> BrainError | None:
    if (worded := _worded(exc, ctx)) is not None:
        return worded
    if exc.status_code == 401:
        return AuthError(_PLAN_ERRORS["subscription_sharing_invalid_user"][1], **ctx)
    if exc.status_code == 403:
        msg = f"ChatGPT refused this request for your plan (policy or region): {exc.message}"
        return AuthError(msg, **ctx)
    return None
