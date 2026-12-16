"""The user's own MCP servers in the gateway (ADR 0062): their tools in the registry, and the
``/connectors`` routes the apps use to check, add, re-check and remove one."""

import asyncio
import logging
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request, params
from jsonschema.exceptions import SchemaError
from pydantic import BaseModel, Field, SecretStr

from enzo.connectors.custom import (
    CustomError,
    CustomServers,
    Saved,
    ServerSpec,
    ToolInfo,
    check_key,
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
        #: Bumped on each add and remove: a check that started before one installs nothing.
        self._generation: dict[str, int] = {}

    def _connector(
        self,
        spec: ServerSpec,
        key: str | None,
        reads: Sequence[str] | None = None,
        *,
        pin: str | None = None,
    ) -> McpConnector:
        return McpConnector(
            server_of(spec, reads, pin=pin),
            client_factory(spec, key, cwd=self._cwd),
            secrets=[key] if key else [],
        )

    async def preview(self, spec: ServerSpec, key: str | None) -> Preview:
        """What the server offers, before anything is saved."""
        self.servers.check_name(spec.name)
        check_key(spec, key)
        tools = await list_tools(self._connector(spec, key), key)
        self._check_tools(spec.name, tools)
        return Preview(name=spec.name, label=spec.label, tools=tool_infos(tools, spec.name))

    async def add(self, spec: ServerSpec, key: str | None, *, reads: Sequence[str]) -> ConnectorOut:
        """Connect and list again (what was shown may have changed), then save and offer. Only
        the tools the user saw as reads (``reads``) may run unasked, now and later."""
        self.servers.check_name(spec.name)
        check_key(spec, key)
        installed = uuid.uuid4().hex
        connector = self._connector(spec, key, reads, pin=installed)
        tools = await list_tools(connector, key)
        self._check_tools(spec.name, tools)  # before saving: nothing is saved that can't run
        listed = {t.name for t in tool_infos(tools, spec.name)}
        saved = self.servers.add(
            spec, key, reads=[r for r in reads if r in listed], installed=installed
        )
        self._bump(saved.name)
        self._install(saved.name, connector, tools)
        return self.status(saved)

    async def check(self, name: str) -> ConnectorOut | None:
        """Connect again (a reconnect: a stop for a rejected key or a rate limit ends here)."""
        saved = self.servers.get(name)
        if saved is None:
            return None
        if name in self.servers.reserved:  # saved before Enzo took the name: never started
            self._fail(
                name,
                f"“{name}” is taken by Enzo's own tools now: remove it, then add it "
                "again under another name",
            )
            return self.status(saved)
        generation = self._generation.get(name, 0)
        key = self.servers.key(name)
        connector = self._connector(saved, key, saved.reads, pin=saved.installed)
        failure: str | None = None
        tools: list[Tool[Any, Any]] = []
        try:
            tools = await list_tools(connector, key)
            self._check_tools(name, tools)
        except CustomError as exc:
            failure = str(exc)
        if self._generation.get(name, 0) != generation:
            # Removed (or removed and added again) while this check ran: it changes nothing.
            log.info("custom.check_outdated", extra={"server": name})
            current = self.servers.get(name)
            return self.status(current) if current else None
        if failure is not None:
            self._fail(name, failure)
        else:
            self._install(name, connector, tools)
        return self.status(saved)

    def remove(self, name: str) -> bool:
        if not self.servers.remove(name):
            return False  # never one of Enzo's own: their tools stay
        self._bump(name)
        self._drop_tools(name)
        for kept in (self._live, self._tools, self._failed):
            kept.pop(name, None)
        return True

    def _drop_tools(self, name: str) -> None:
        """Take its tools out of the offer. A server saved under a name Enzo took since never
        had tools installed, and that group is Enzo's own now (its Maps tools): leave it."""
        if name not in self.servers.reserved:
            self._registry.replace_group(name, [])

    def _bump(self, name: str) -> None:
        self._generation[name] = self._generation.get(name, 0) + 1

    def start(self) -> None:
        """List every saved server in the background: a slow one never holds up the gateway."""
        try:
            saved_servers = self.servers.all()
        except CustomError as exc:  # shown by /connectors; the gateway starts anyway
            log.warning("custom.not_started", extra={"why": str(exc)})
            return
        for saved in saved_servers:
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
        self._drop_tools(name)
        self._live.pop(name, None)
        self._tools.pop(name, None)
        self._failed[name] = why
        log.warning("custom.failed", extra={"server": name, "why": why})

    def _check_tools(self, name: str, tools: list[Tool[Any, Any]]) -> None:
        """Its tools can be offered: no clash with Enzo's own, no repeated name, schemas Enzo
        can use. Checked before anything is saved or swapped in."""
        taken = {t.name for t in self._registry.all() if t.group != name}
        clash = sorted(t.name for t in tools if t.name in taken)
        if clash:
            msg = f"its tools would clash with Enzo's own ({', '.join(clash)}): pick another name"
            raise CustomError(msg)
        try:
            self._registry.check_group(name, tools)
        except ValueError as exc:
            msg = f"its tools can't be used: {str(exc)[:300]}"
            raise CustomError(msg) from exc
        except SchemaError as exc:  # not a ValueError: the schema itself is not JSON Schema
            why = exc.message[:200]
            msg = f"its tools can't be used: a tool's arguments are described wrongly ({why})"
            raise CustomError(msg) from exc


def custom_connector_routes(auth: params.Depends) -> APIRouter:
    router = APIRouter(prefix="/connectors", dependencies=[auth])

    def of(request: Request) -> UserConnectors:
        connectors: UserConnectors | None = getattr(request.app.state, "custom_connectors", None)
        if connectors is None:
            raise HTTPException(503, "connectors are not available in this gateway")
        return connectors

    @router.get("")
    async def listed(request: Request) -> list[ConnectorOut]:
        try:
            return of(request).statuses()
        except CustomError as exc:
            raise HTTPException(422, str(exc)) from exc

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
        try:
            out = await of(request).check(name)
        except CustomError as exc:
            raise HTTPException(422, str(exc)) from exc
        if out is None:
            raise HTTPException(404, f"no connector called {name}")
        return out

    @router.delete("/{name}")
    async def remove(name: str, request: Request) -> dict[str, bool]:
        try:
            found = of(request).remove(name)
        except CustomError as exc:
            raise HTTPException(422, str(exc)) from exc
        if not found:
            raise HTTPException(404, f"no connector called {name}")
        return {"removed": True}

    return router


def _spec(body: ConnectorIn) -> ServerSpec:
    return ServerSpec(**body.model_dump(exclude={"key", "reads"}))


def _key(body: ConnectorIn) -> str | None:
    key = body.key.get_secret_value().strip() if body.key else ""
    return key or None
