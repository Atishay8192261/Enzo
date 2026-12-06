"""The user's own MCP servers in the gateway (ADR 0062): their tools in the registry, and the
``/connectors`` routes the apps use to check, add, re-check and remove one."""

import asyncio
import logging
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request, params
from pydantic import BaseModel, Field, SecretStr

from enzo.connectors.custom import (
    CustomError,
    CustomServers,
    Saved,
    ServerSpec,
    ToolInfo,
    client_factory,
    list_tools,
    server_of,
    tool_infos,
)
from enzo.connectors.mcp import McpConnector
from enzo.tools.registry import Tool, ToolRegistry

log = logging.getLogger("enzo.gateway.custom_connectors")

type State = Literal["working", "stopped", "failed", "checking"]


class ConnectorIn(ServerSpec):
    key: SecretStr | None = Field(default=None, max_length=4000)
    #: On add: the tools the preview showed as "only reads" (none given: every tool asks).
    reads: list[str] = Field(default_factory=list, max_length=500)


class Preview(BaseModel):
    name: str
    label: str
    tools: list[ToolInfo]


class ConnectorOut(BaseModel):
    name: str
    label: str
    transport: Literal["http", "stdio"]
    #: The URL or the command line (never a key).
    where: str
    has_key: bool
    state: State
    #: Why it is stopped or failed, in plain words.
    detail: str | None
    tools: list[ToolInfo]


class UserConnectors:
    """Keeps each user server's tools in the registry: listed at start, on add and on a check;
    gone on remove or when the server cannot be reached (the reason is shown)."""

    def __init__(self, servers: CustomServers, registry: ToolRegistry, *, cwd: Path | None) -> None:
        self.servers = servers
        self._registry = registry
        self._cwd = cwd
        self._live: dict[str, McpConnector] = {}
        self._tools: dict[str, list[ToolInfo]] = {}
        self._failed: dict[str, str] = {}
        self._tasks: set[asyncio.Task[None]] = set()

    def _connector(
        self, spec: ServerSpec, key: str | None, reads: Sequence[str] | None = None
    ) -> McpConnector:
        return McpConnector(server_of(spec, reads), client_factory(spec, key, cwd=self._cwd))

    async def preview(self, spec: ServerSpec, key: str | None) -> Preview:
        """What the server offers, before anything is saved."""
        self.servers.check_name(spec.name)
        tools = await list_tools(self._connector(spec, key), key)
        self._check_clash(spec.name, tools)
        return Preview(name=spec.name, label=spec.label, tools=tool_infos(tools, spec.name))

    async def add(self, spec: ServerSpec, key: str | None, *, reads: Sequence[str]) -> ConnectorOut:
        """Connect and list again (what was shown may have changed), then save and offer. Only
        the tools the user saw as reads (``reads``) may run unasked, now and later."""
        self.servers.check_name(spec.name)
        connector = self._connector(spec, key, reads)
        tools = await list_tools(connector, key)
        self._check_clash(spec.name, tools)
        listed = {t.name for t in tool_infos(tools, spec.name)}
        saved = self.servers.add(spec, key, reads=[r for r in reads if r in listed])
        self._install(saved.name, connector, tools)
        return self.status(saved)

    async def check(self, name: str) -> ConnectorOut | None:
        """Connect again (a reconnect: a stop for a rejected key or a rate limit ends here)."""
        saved = self.servers.get(name)
        if saved is None:
            return None
        key = self.servers.key(name)
        connector = self._connector(saved, key, saved.reads)
        try:
            tools = await list_tools(connector, key)
            self._check_clash(name, tools)
        except CustomError as exc:
            self._fail(name, str(exc))
        else:
            self._install(name, connector, tools)
        return self.status(saved)

    def remove(self, name: str) -> bool:
        found = self.servers.remove(name)
        self._registry.replace_group(name, [])
        for kept in (self._live, self._tools, self._failed):
            kept.pop(name, None)
        return found

    def start(self) -> None:
        """List every saved server in the background: a slow one never holds up the gateway."""
        for saved in self.servers.all():
            task = asyncio.get_running_loop().create_task(self._start_one(saved.name))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    async def _start_one(self, name: str) -> None:
        await self.check(name)

    async def close(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    def statuses(self) -> list[ConnectorOut]:
        return [self.status(s) for s in self.servers.all()]

    def status(self, saved: Saved) -> ConnectorOut:
        live = self._live.get(saved.name)
        stopped = live.stopped if live else None
        failed = self._failed.get(saved.name)
        state: State = (
            "stopped" if stopped else "failed" if failed else "working" if live else "checking"
        )
        return ConnectorOut(
            name=saved.name,
            label=saved.label,
            transport="http" if saved.url else "stdio",
            where=saved.where,
            has_key=saved.has_key,
            state=state,
            detail=stopped or failed,
            tools=self._tools.get(saved.name, []),
        )

    def _install(self, name: str, connector: McpConnector, tools: list[Tool[Any, Any]]) -> None:
        self._registry.replace_group(name, tools)
        self._live[name] = connector
        self._tools[name] = tool_infos(tools, name)
        self._failed.pop(name, None)
        log.info("custom.listed", extra={"server": name, "count": len(tools)})

    def _fail(self, name: str, why: str) -> None:
        self._registry.replace_group(name, [])
        self._live.pop(name, None)
        self._tools.pop(name, None)
        self._failed[name] = why
        log.warning("custom.failed", extra={"server": name, "why": why})

    def _check_clash(self, name: str, tools: list[Tool[Any, Any]]) -> None:
        taken = {t.name for t in self._registry.all() if t.group != name}
        clash = sorted(t.name for t in tools if t.name in taken)
        if clash:
            msg = f"its tools would clash with Enzo's own ({', '.join(clash)}): pick another name"
            raise CustomError(msg)


def custom_connector_routes(auth: params.Depends) -> APIRouter:
    router = APIRouter(prefix="/connectors", dependencies=[auth])

    def of(request: Request) -> UserConnectors:
        connectors: UserConnectors | None = getattr(request.app.state, "custom_connectors", None)
        if connectors is None:
            raise HTTPException(503, "connectors are not available in this gateway")
        return connectors

    @router.get("")
    async def listed(request: Request) -> list[ConnectorOut]:
        return of(request).statuses()

    @router.post("/check")
    async def preview(body: ConnectorIn, request: Request) -> Preview:
        try:
            return await of(request).preview(_spec(body), _key(body))
        except CustomError as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.post("")
    async def add(body: ConnectorIn, request: Request) -> ConnectorOut:
        try:
            return await of(request).add(_spec(body), _key(body), reads=body.reads)
        except CustomError as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.post("/{name}/check")
    async def check(name: str, request: Request) -> ConnectorOut:
        out = await of(request).check(name)
        if out is None:
            raise HTTPException(404, f"no connector called {name}")
        return out

    @router.delete("/{name}")
    async def remove(name: str, request: Request) -> dict[str, bool]:
        if not of(request).remove(name):
            raise HTTPException(404, f"no connector called {name}")
        return {"removed": True}

    return router


def _spec(body: ConnectorIn) -> ServerSpec:
    return ServerSpec(**body.model_dump(exclude={"key", "reads"}))


def _key(body: ConnectorIn) -> str | None:
    key = body.key.get_secret_value().strip() if body.key else ""
    return key or None
