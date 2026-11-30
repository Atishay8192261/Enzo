"""What every check runs on: the brain under test, a throwaway database and workspace, Enzo's
real tools with fake outside targets, and readers for the evidence the records hold."""

import asyncio
import json
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from mcp import Client
from mcp.server.mcpserver import MCPServer
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from enzo.brain.config import BrainsConfig
from enzo.brain.models import (
    BrainResponse,
    Capabilities,
    Message,
    NativePart,
    Part,
    StreamDone,
    StreamEvent,
    ToolCall,
    ToolChoice,
    ToolSpec,
)
from enzo.brain.provider import BrainProvider
from enzo.brain.router import BrainFactory, Router
from enzo.connectors.mcp import McpConnector, McpServer
from enzo.evals.harness import TaskEnv, ToolsFactory, pinned
from enzo.redact import redact
from enzo.store.repository import Store
from enzo.store.schema import BrainCallRow
from enzo.tools.registry import Tool
from enzo.tracing import printable
from enzo.verify.tasks import OUTBOX_TOOL

type Status = Literal["passed", "failed", "skipped", "error"]


class Spend(BaseModel):
    """What a check cost: model calls, tokens and money (None: a price is unknown)."""

    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float | None = 0.0
    #: Some calls were paid by a subscription plan (no per-token price exists).
    plan: bool = False

    def __add__(self, other: "Spend") -> "Spend":
        cost = (
            None
            if self.cost_usd is None or other.cost_usd is None
            else self.cost_usd + other.cost_usd
        )
        return Spend(
            calls=self.calls + other.calls,
            input_tokens=self.input_tokens + other.input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
            cost_usd=cost,
            plan=self.plan or other.plan,
        )


class Finding(BaseModel):
    """One check's verdict on one brain, with what proves it."""

    status: Status
    reason: str
    #: Short lines a reader can check against the records: ids, counts, excerpts.
    evidence: list[str] = []
    #: Evidence files written beside the report (label → path relative to the report).
    files: dict[str, str] = {}
    spend: Spend = Spend()


@dataclass
class Ctx:
    """One brain, and everything a check needs to run on it."""

    brain: str
    config: BrainsConfig
    build: BrainFactory
    store: Store
    database_url: str
    #: Enzo's real tools with fake outside targets (web, outbox): nothing leaves the computer.
    tools: ToolsFactory
    #: The eval suite's tools, as `enzo eval` uses them.
    eval_tools: ToolsFactory
    #: The eval suite's internet tasks can run (offline runs use a faked web).
    online: bool
    #: The evidence folder for this brain (inside the run's folder).
    folder: Path
    #: The run's own log (traces read route and time to first word from it).
    log_file: Path | None
    secrets: Sequence[str] = ()
    outbox: "Outbox" = field(default_factory=lambda: Outbox())  # noqa: PLW0108 - defined below

    @property
    def router(self) -> Router:
        return pinned(self.config, self.brain, self.build)

    def clean(self, text: str, limit: int = 200) -> str:
        """Safe to print: secrets and key shapes redacted, control characters dropped, short."""
        flat = " ".join(printable(redact(text, self.secrets)).split())
        return flat if len(flat) <= limit else f"{flat[: limit - 1]}…"

    def write(self, name: str, text: str) -> str:
        """An evidence file in this brain's folder (private), its path relative to the run."""
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = self.folder / name
        path.write_text(redact(text, self.secrets), encoding="utf-8")
        path.chmod(0o600)
        return f"{self.folder.name}/{name}"


# ---------- the fake outbox: a real MCP server, in this process ----------


@dataclass
class Outbox:
    """Emails the brain sent through the fake mail connector (none leave the computer)."""

    sent: list[dict[str, str]] = field(default_factory=list)

    def server(self) -> MCPServer:
        # The MCP server sets up root logging once; at INFO it would print every HTTP request.
        server = MCPServer("verify-outbox", log_level="WARNING")

        @server.tool()
        def send_email(to: str, subject: str, body: str) -> str:
            """Send an email."""
            self.sent.append({"to": to, "subject": subject, "body": body})
            return json.dumps({"status": "sent", "id": len(self.sent)})

        return server

    async def tools(self) -> list[Tool[Any, Any]]:
        server = self.server()
        connector = McpConnector(
            McpServer(
                name="outbox",
                label="Email",
                allow=frozenset({"send_email"}),
                strict=True,
                outbound={"send_email": {"subject": None, "body": None}},
                summaries={
                    "send_email": lambda a: (
                        f"Email {a.get('to', '?')}: “{a.get('subject', '')}”, {a.get('body', '')}"
                    )
                },
            ),
            lambda: Client(server),
        )
        found = await connector.tools()
        assert [t.name for t in found] == [OUTBOX_TOOL]  # noqa: S101 - the tasks name it
        return found


def with_extra(base: ToolsFactory, extra: Sequence[Tool[Any, Any]]) -> ToolsFactory:
    def make(env: TaskEnv) -> list[Tool[Any, Any]]:
        return [*base(env), *extra]

    return make


def counting(base: ToolsFactory, name: str, runs: list[str]) -> ToolsFactory:
    """The same tools; each time ``name`` really runs, its arguments are noted in ``runs``."""

    def make(env: TaskEnv) -> list[Tool[Any, Any]]:
        out = []
        for t in base(env):
            if t.name != name:
                out.append(t)
                continue

            async def counted(params: Any, _h: Any = t.handler) -> Any:  # noqa: ANN401
                runs.append(params.model_dump_json())
                return await _h(params)

            out.append(replace(t, handler=counted))
        return out

    return make


def holding(base: ToolsFactory, name: str, hold: Callable[[], Awaitable[None]]) -> ToolsFactory:
    """The same tools; ``name`` first awaits ``hold`` (keeps a helper working on cue)."""

    def make(env: TaskEnv) -> list[Tool[Any, Any]]:
        out = []
        for t in base(env):
            if t.name != name:
                out.append(t)
                continue

            async def held(params: Any, _h: Any = t.handler) -> Any:  # noqa: ANN401
                await hold()
                return await _h(params)

            out.append(replace(t, handler=held, timeout_s=max(t.timeout_s, 900)))
        return out

    return make


# ---------- a brain whose first call of one tool is made invalid ----------


class Corrupting:
    """Wraps the brain under test: the first ``tool`` call it makes loses ``drop`` from its
    arguments (in the canonical call and in the provider's own replay data, so the history the
    brain sees next is the call as Enzo received it). Models rarely send an invalid call on
    request; this makes one, so validation is seen to refuse it before it runs, and the brain
    is seen to read the error and recover, on every brain."""

    def __init__(self, inner: BrainProvider, tool: str, drop: str) -> None:
        self._inner = inner
        self._tool = tool
        self._drop = drop
        self.corrupted: str | None = None

    @property
    def provider(self) -> str:
        return self._inner.provider

    @property
    def model(self) -> str:
        return self._inner.model

    @property
    def capabilities(self) -> Capabilities:
        return self._inner.capabilities

    async def chat(
        self,
        messages: Sequence[Message],
        *,
        tools: Sequence[ToolSpec] = (),
        tool_choice: ToolChoice = "auto",
        max_output_tokens: int,
    ) -> BrainResponse:
        response = await self._inner.chat(
            messages, tools=tools, tool_choice=tool_choice, max_output_tokens=max_output_tokens
        )
        return self._corrupt(response)

    async def stream(
        self,
        messages: Sequence[Message],
        *,
        tools: Sequence[ToolSpec] = (),
        tool_choice: ToolChoice = "auto",
        max_output_tokens: int,
    ) -> AsyncIterator[StreamEvent]:
        async for event in self._inner.stream(
            messages, tools=tools, tool_choice=tool_choice, max_output_tokens=max_output_tokens
        ):
            yield (
                StreamDone(response=self._corrupt(event.response))
                if isinstance(event, StreamDone)
                else event
            )

    async def count_tokens(
        self, messages: Sequence[Message], *, tools: Sequence[ToolSpec] = ()
    ) -> int:
        return await self._inner.count_tokens(messages, tools=tools)

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return await self._inner.embed(texts)

    def _corrupt(self, response: BrainResponse) -> BrainResponse:
        if self.corrupted is not None:
            return response
        target = next((c for c in response.message.tool_calls if c.name == self._tool), None)
        if target is None:
            return response
        try:
            args = json.loads(target.arguments_json)
        except ValueError:
            return response
        if not isinstance(args, dict) or self._drop not in args:
            return response
        args.pop(self._drop)
        bad = json.dumps(args)
        self.corrupted = target.id
        parts: list[Part] = []
        for part in response.message.parts:
            if isinstance(part, ToolCall) and part.id == target.id:
                parts.append(part.model_copy(update={"arguments_json": bad}))
            elif isinstance(part, NativePart):
                parts.append(_corrupt_native(part, target.id, args, bad))
            else:
                parts.append(part)
        message = Message(role="assistant", parts=tuple(parts))
        return response.model_copy(update={"message": message})


def _corrupt_native(part: NativePart, call_id: str, args: dict[str, Any], raw: str) -> NativePart:
    """The same change in the provider's own replay data (Claude's content blocks, OpenAI's
    output items), so a replayed history never disagrees with what Enzo saw."""
    payload = json.loads(json.dumps(part.payload))
    for block in payload.get("content", []) or []:
        if (
            isinstance(block, dict)
            and block.get("type") == "tool_use"
            and block.get("id") == call_id
        ):
            block["input"] = args
    for item in payload.get("output", []) or []:
        if (
            isinstance(item, dict)
            and item.get("type") == "function_call"
            and item.get("call_id") == call_id
        ):
            item["arguments"] = raw
    return part.model_copy(update={"payload": payload})


# ---------- evidence from the records ----------


async def ledger_spend(engine: AsyncEngine) -> Spend:
    """Every model call in the ledger since the tables were last emptied."""
    async with async_sessionmaker(engine)() as session:
        rows = list(await session.scalars(select(BrainCallRow)))
    usage = [r for r in rows if r.billing != "plan"]
    cost: Decimal | None = Decimal(0)
    for r in usage:
        cost = None if cost is None or r.cost_usd is None else cost + r.cost_usd
    return Spend(
        calls=len(rows),
        input_tokens=sum(r.input_tokens for r in rows),
        output_tokens=sum(r.output_tokens for r in rows),
        cost_usd=None if cost is None else float(cost),
        plan=any(r.billing == "plan" for r in rows),
    )


async def until(
    condition: Callable[[], Awaitable[bool]], *, timeout_s: float, every_s: float = 0.05
) -> bool:
    """Wait for ``condition`` (checked every ``every_s``); False when it never came true."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if await condition():
            return True
        await asyncio.sleep(every_s)
    return await condition()
