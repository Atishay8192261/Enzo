"""The user's own MCP servers in the gateway (ADR 0062): their tools in the registry, and the
``/connectors`` routes the apps use to check, add, re-check and remove one."""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request, params
from fastapi.responses import HTMLResponse, RedirectResponse
from jsonschema.exceptions import SchemaError
from pydantic import BaseModel, Field, SecretStr

from enzo.connectors.again import KEEPS_TRYING, TryAgain, busy
from enzo.connectors.custom import (
    CustomError,
    CustomServers,
    Saved,
    ServerSpec,
    ToolInfo,
    check_key,
    client_factory,
    list_tools,
    run_folder,
    server_of,
    short_name,
    tool_infos,
)
from enzo.connectors.known import KNOWN
from enzo.connectors.limits import limit_for
from enzo.connectors.mcp import McpConnector
from enzo.connectors.sign_in import (
    CALLBACK_PATH,
    Attempt,
    Provider,
    SignIns,
    SignInStorage,
    saved_provider,
)
from enzo.gateway.chatgpt import _NO_STORE, LOOPBACK, _page
from enzo.tools.registry import Tool, ToolRegistry

log = logging.getLogger("enzo.gateway.custom_connectors")

type State = Literal["working", "stopped", "failed", "checking"]


class ConnectorIn(ServerSpec):
    key: SecretStr | None = Field(default=None, max_length=4000)
    #: On add: the tools the preview showed as "only reads" (none given: every tool asks).
    reads: list[str] = Field(default_factory=list, max_length=500)
    #: On add of a signed-in server: the sign-in attempt that gave its tokens (ADR 0098).
    login_id: str | None = Field(default=None, max_length=100)
    #: On sign-in: Connect was pressed for a service Enzo offers, so add it once signed in (ADR
    #: 0120). For any other address this changes nothing: its tools are shown first.
    add: bool = False


class Preview(BaseModel):
    name: str
    label: str
    tools: list[ToolInfo]
    #: What Enzo keeps to at this service (ADR 0115), e.g. that it can only read there.
    note: str | None = None


class SignInStarted(BaseModel):
    login_id: str
    #: Open this in the browser: a local address on the gateway that forwards to the server's page.
    url: str


class ToolSwitch(BaseModel):
    on: bool


class ConnectorOut(BaseModel):
    name: str
    label: str
    transport: Literal["http", "stdio"]
    #: The URL or the command line (never a key).
    where: str
    has_key: bool
    #: Signed in to rather than given a key (ADR 0098).
    sign_in: bool
    state: State
    #: Why it is stopped or failed, in plain words.
    detail: str | None
    tools: list[ToolInfo]


class SignInStatus(BaseModel):
    status: Literal["pending", "connected", "failed"]
    message: str | None
    #: The tools, once connected: the apps show them for the user to confirm the reads.
    preview: Preview | None = None
    #: The connector, when it was added at once: a service Enzo offers (ADR 0120).
    added: ConnectorOut | None = None


class UserConnectors:
    """Keeps each user server's tools in the registry: listed at start, on add and on a check;
    gone on remove or when the server cannot be reached (the reason is shown)."""

    def __init__(
        self,
        servers: CustomServers,
        registry: ToolRegistry,
        *,
        cwd: Path | None = None,
        port: int = 8787,
    ) -> None:
        """``cwd``: where command servers run (their own folder, ``run_folder``, by default)."""
        self.servers = servers
        self.base = f"http://{LOOPBACK}:{port}"
        self.sign_ins = SignIns(self.base + CALLBACK_PATH)
        self._registry = registry
        self._cwd = run_folder() if cwd is None else cwd
        self._live: dict[str, McpConnector] = {}
        self._tools: dict[str, list[ToolInfo]] = {}
        #: Every tool each server lists, the ones turned off too.
        self._listed: dict[str, list[Tool[Any, Any]]] = {}
        self._failed: dict[str, str] = {}
        #: Each signed-in server's sign-in, shared by every connector made for it.
        self._auth: dict[str, Provider] = {}
        #: Servers that were out of reach are tried again by themselves.
        self._again = TryAgain(self.check)
        #: Per name, one add at a time: a second window waits, then hears it is there already.
        self._adding: dict[str, asyncio.Lock] = {}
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
        auth = None
        if spec.sign_in:  # ``key`` is not used: its tokens are kept (and refreshed) in the vault
            auth = self._sign_in_of(spec)
            key = None
        return McpConnector(
            server_of(spec, reads, pin=pin),
            client_factory(spec, key, cwd=self._cwd, auth=auth),
            secrets=auth.secrets if auth else [key] if key else [],
            changed=lambda: self._again.now(spec.name),
        )

    def _sign_in_of(self, spec: ServerSpec) -> Provider:
        """One sign-in per saved server, whichever connector uses it: a refresh token works once,
        and a chat that is still running holds the tools from before a check."""
        found = self._auth.get(spec.name)
        if found is not None:
            found.reload()
            return found

        def keep(tokens: str) -> None:
            # A renewal that ends after a remove or a new sign-in must not bring the old one back.
            if self._auth.get(spec.name) is made:
                self.servers.keep(spec.name, tokens)

        storage = SignInStorage(self.servers.key(spec.name), keep)
        made = saved_provider(spec, self.sign_ins.callback_url, storage)
        self._auth[spec.name] = made
        return made

    def _keep_sign_in(self, name: str, tokens: str) -> None:
        """New tokens from a sign-in attempt: whoever uses the old ones is done."""
        self._auth.pop(name, None)
        self.servers.keep(name, tokens)

    async def preview(self, spec: ServerSpec, key: str | None) -> Preview:
        """What the server offers, before anything is saved."""
        self.servers.check_name(spec.name)
        check_key(spec, key)
        if spec.sign_in:
            msg = "sign in first: the tools are shown once you have"
            raise CustomError(msg)
        tools = await list_tools(self._connector(spec, key), key)
        self._check_tools(spec.name, tools)
        return self._preview(spec, tools)

    def _preview(self, spec: ServerSpec, tools: list[Tool[Any, Any]]) -> Preview:
        limit = limit_for(spec.url)
        return Preview(
            name=spec.name,
            label=spec.label,
            tools=tool_infos(tools, spec.name),
            note=limit.note if limit else None,
        )

    async def add(
        self,
        spec: ServerSpec,
        key: str | None,
        *,
        reads: Sequence[str],
        login_id: str | None = None,
    ) -> ConnectorOut:
        """Connect and list again (what was shown may have changed), then save and offer. Only
        the tools the user saw as reads (``reads``) may run unasked, now and later. A signed-in
        server (``login_id``) takes the tokens its sign-in attempt gave."""
        attempt = None
        if spec.sign_in:
            self.servers.check_name(spec.name)
            attempt = self._attempt(login_id, spec)
            if attempt.status != "connected":
                msg = "sign in first: this sign-in has not finished"
                raise CustomError(msg)
        out = await self._add(spec, key, reads=reads, attempt=attempt)
        if login_id:
            self.sign_ins.forget(login_id)
        return out

    async def _add(
        self, spec: ServerSpec, key: str | None, *, reads: Sequence[str], attempt: Attempt | None
    ) -> ConnectorOut:
        async with self._adding.setdefault(spec.name, asyncio.Lock()):
            return await self._add_now(spec, key, reads=reads, attempt=attempt)

    async def _add_now(
        self, spec: ServerSpec, key: str | None, *, reads: Sequence[str], attempt: Attempt | None
    ) -> ConnectorOut:
        self.servers.check_name(spec.name)
        check_key(spec, key)
        if attempt is not None:
            self._keep_sign_in(spec.name, attempt.storage.dump())
        installed = uuid.uuid4().hex
        connector = self._connector(spec, key, reads, pin=installed)
        try:
            tools = await list_tools(connector, key)
            self._check_tools(spec.name, tools)  # before saving: nothing is saved that can't run
        except CustomError:
            if spec.sign_in:
                self._auth.pop(spec.name, None)
                self.servers.discard(spec.name)
            raise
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
        key = None if saved.sign_in else self.servers.key(name)
        connector = self._connector(saved, key, saved.reads, pin=saved.installed)
        failure: CustomError | None = None
        self._again.hold(name)
        tools: list[Tool[Any, Any]] = []
        try:
            tools = await list_tools(connector, key)
            self._check_tools(name, tools)
        except CustomError as exc:
            failure = exc
        if self._generation.get(name, 0) != generation:
            # Removed (or removed and added again) while this check ran: it changes nothing.
            log.info("custom.check_outdated", extra={"server": name})
            current = self.servers.get(name)
            return self.status(current) if current else None
        if failure is not None and failure.temporary:
            self._fail(name, f"{str(failure).rstrip('.')}. {KEEPS_TRYING}")
            self._again.later(name, busy=busy(failure))
        elif failure is not None:
            self._fail(name, str(failure))
            self._again.stop(name)
        else:
            self._install(name, connector, tools)
        return self.status(saved)

    async def start_sign_in(self, spec: ServerSpec, *, add: bool = False) -> SignInStarted:
        """Begin signing in to a server that is not saved yet (ADR 0098). ``add``: a service Enzo
        offers is added as soon as that is done, also when the app was closed meanwhile (0120)."""
        self.servers.check_name(spec.name)
        if not spec.sign_in:
            msg = "this server is not set to sign in"
            raise CustomError(msg)
        if not (add and spec.url in KNOWN):
            return await self._begin(spec)

        async def keep(attempt: Attempt) -> None:
            reads = [t.name for t in tool_infos(attempt.tools, spec.name) if not t.changes]
            await self._add(spec, None, reads=reads, attempt=attempt)
            attempt.added = True

        return await self._begin(spec, keep=keep)

    async def sign_in_again(self, name: str) -> SignInStarted | None:
        """A new attempt for a saved server whose sign-in ran out (``/connectors check``)."""
        saved = self.servers.get(name)
        if saved is None:
            return None
        if not saved.sign_in:
            msg = f"“{name}” uses a key, not a sign-in"
            raise CustomError(msg)

        async def keep(attempt: Attempt) -> None:
            """The new tokens, kept before the attempt says it is connected."""
            now = self.servers.get(name)
            if now is None or now.installed != saved.installed:
                msg = f"“{name}” was removed while you signed in, so nothing was connected."
                raise CustomError(msg)
            self._keep_sign_in(name, attempt.storage.dump())
            await self.check(name)

        return await self._begin(saved, keep=keep, again=True)

    async def _begin(
        self,
        spec: ServerSpec,
        *,
        keep: Callable[[Attempt], Awaitable[None]] | None = None,
        again: bool = False,
    ) -> SignInStarted:
        def connector_for(auth: Provider) -> McpConnector:
            return McpConnector(
                server_of(spec),
                client_factory(spec, None, cwd=self._cwd, auth=auth),
                secrets=auth.secrets,
            )

        attempt = await self.sign_ins.start(spec, connector_for, again=again, keep=keep)
        return SignInStarted(login_id=attempt.id, url=f"{self.base}/auth/mcp/{attempt.id}")

    def sign_in_status(self, login_id: str) -> SignInStatus | None:
        attempt = self.sign_ins.attempt(login_id)
        if attempt is None:
            return None
        if attempt.added:
            limit, saved = limit_for(attempt.spec.url), self.servers.get(attempt.spec.name)
            return SignInStatus(
                status="connected",
                message=limit.note if limit else None,
                added=self.status(saved) if saved else None,
            )
        if attempt.status != "connected" or attempt.again:
            return SignInStatus(status=attempt.status, message=attempt.message)
        try:
            self._check_tools(attempt.spec.name, attempt.tools)
        except CustomError as exc:
            return SignInStatus(status="failed", message=str(exc))
        return SignInStatus(
            status="connected",
            message=None,
            preview=self._preview(attempt.spec, attempt.tools),
        )

    async def finish_sign_in(self, params: dict[str, str]) -> Attempt | None:
        """The browser came back with a code. A saved server signing in again takes its new
        tokens and reconnects (``keep``), also when the browser stopped waiting."""
        return await self.sign_ins.finish(params)

    def _attempt(self, login_id: str | None, spec: ServerSpec) -> Attempt:
        attempt = self.sign_ins.attempt(login_id or "")
        if (
            attempt is None
            or attempt.again
            or attempt.added
            or (attempt.spec.name, attempt.spec.url)
            != (
                spec.name,
                spec.url,
            )
        ):
            msg = "this sign-in expired or is for another server: sign in again"
            raise CustomError(msg)
        return attempt

    def remove(self, name: str) -> bool:
        if not self.servers.remove(name):
            return False  # never one of Enzo's own: their tools stay
        self._bump(name)
        self._again.stop(name)
        self._drop_tools(name)
        self._registry.unusable.pop(name, None)
        for kept in (self._live, self._tools, self._listed, self._failed, self._auth):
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
        await self.sign_ins.close()
        await self._again.close()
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
            sign_in=saved.sign_in,
            state=state,
            detail=stopped or failed,
            tools=self._tools.get(saved.name, []),
        )

    async def set_tool(self, name: str, tool: str, *, on: bool) -> ConnectorOut | None:
        """Turn one of its tools on or off: an off tool is never offered to the model. None if
        there is no such server."""
        saved = self.servers.get(name)
        if saved is None:
            return None
        listed = self._listed.get(name)
        connector = self._live.get(name)
        if listed is None or connector is None:
            msg = f"{name} is not connected right now: check it first (/connectors check {name})"
            raise CustomError(msg)
        if tool not in {short_name(t, name) for t in listed}:
            msg = f"{name} has no tool called “{tool}”"
            raise CustomError(msg)
        off = set(saved.off) - {tool} if on else {*saved.off, tool}
        # While a tool was off another group could take its name: check before saving, so a
        # clash is a plain refusal and the file never says on what the registry can't hold.
        self._check_tools(name, [t for t in listed if short_name(t, name) not in off])
        updated = self.servers.set_off(name, sorted(off)) or saved
        self._install(name, connector, listed)
        return self.status(updated)

    def _install(self, name: str, connector: McpConnector, tools: list[Tool[Any, Any]]) -> None:
        """Offer its tools, but not the ones the user turned off (read now: a check that was
        running when one was turned off still leaves it off)."""
        saved = self.servers.get(name)
        off = frozenset(saved.off) if saved else frozenset()
        self._registry.replace_group(name, [t for t in tools if short_name(t, name) not in off])
        self._live[name] = connector
        self._listed[name] = tools
        self._tools[name] = tool_infos(tools, name, off)
        self._failed.pop(name, None)
        self._registry.unusable.pop(name, None)
        self._again.stop(name)
        log.info("custom.listed", extra={"server": name, "count": len(tools)})

    def _fail(self, name: str, why: str) -> None:
        self._drop_tools(name)
        self._live.pop(name, None)
        self._tools.pop(name, None)
        self._listed.pop(name, None)
        self._failed[name] = why
        if name not in self.servers.reserved:
            # For the model, unfenced: never ``why``, which may hold the server's own words.
            self._registry.unusable[name] = (
                f"The connector “{name}” does not work right now. /connectors check {name} says "
                "why and tries again."
            )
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


def _sign_in_routes(router: APIRouter, of: Callable[[Request], UserConnectors]) -> None:
    """Signing in to a server: start, ask how it goes, cancel, and again for a saved one."""

    @router.post("/sign-in")
    async def sign_in(body: ConnectorIn, request: Request) -> SignInStarted:
        try:
            return await of(request).start_sign_in(_spec(body), add=body.add)
        except CustomError as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.get("/sign-in/{login_id}")
    async def sign_in_status(login_id: str, request: Request) -> SignInStatus:
        found = of(request).sign_in_status(login_id)
        if found is None:
            raise HTTPException(404, "this sign-in expired: start again")
        return found

    @router.delete("/sign-in/{login_id}")
    async def cancel_sign_in(login_id: str, request: Request) -> SignInStatus:
        attempt = await of(request).sign_ins.cancel(login_id)
        if attempt is None:
            raise HTTPException(404, "this sign-in expired: start again")
        if attempt.added:  # too late: it was added just before
            return _found(of(request).sign_in_status(login_id), attempt.spec.name)
        return SignInStatus(status=attempt.status, message=attempt.message)

    @router.post("/{name}/sign-in")
    async def sign_in_again(name: str, request: Request) -> SignInStarted:
        try:
            started = await of(request).sign_in_again(name)
        except CustomError as exc:
            raise HTTPException(422, str(exc)) from exc
        return _found(started, name)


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
            return await of(request).add(
                _spec(body), _key(body), reads=body.reads, login_id=body.login_id
            )
        except CustomError as exc:
            raise HTTPException(422, str(exc)) from exc

    _sign_in_routes(router, of)

    @router.post("/{name}/check")
    async def check(name: str, request: Request) -> ConnectorOut:
        try:
            out = await of(request).check(name)
        except CustomError as exc:
            raise HTTPException(422, str(exc)) from exc
        return _found(out, name)

    @router.put("/{name}/tools/{tool}")
    async def switch(name: str, tool: str, body: ToolSwitch, request: Request) -> ConnectorOut:
        try:
            out = await of(request).set_tool(name, tool, on=body.on)
        except CustomError as exc:
            raise HTTPException(422, str(exc)) from exc
        return _found(out, name)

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


def mcp_sign_in_routes() -> APIRouter:
    """The two browser routes of a sign-in (no bearer token: a browser can't send one; each
    attempt's random id and single-use state protect them, and access logs drop their query)."""
    router = APIRouter()

    def of(request: Request) -> UserConnectors:
        connectors: UserConnectors = request.app.state.custom_connectors
        return connectors

    # Before the {login_id} route, which would otherwise take "callback" as an id.
    @router.get(CALLBACK_PATH, include_in_schema=False)
    async def callback(request: Request) -> HTMLResponse:
        attempt = await of(request).finish_sign_in(dict(request.query_params))
        if attempt is None:
            return _page("This sign-in is unknown or expired", "Start again from Enzo.", 400, _BACK)
        if attempt.status == "connected":
            label = attempt.spec.label
            return _page(
                "Signed in to Enzo",
                f"{label} is connected. You can close this tab and go back to Enzo."
                if attempt.again or attempt.added
                else f"You are signed in to {label}. Go back to Enzo to add it.",
                link=_BACK,
            )
        if attempt.status == "pending":
            return _page(
                "Still finishing",
                f"{attempt.spec.label} is slow to answer. You can close this tab: Enzo goes on by "
                "itself and shows when it is connected.",
                link=_BACK,
            )
        return _page("The sign-in did not finish", attempt.message or "Try again.", 400, _BACK)

    @router.get("/auth/mcp/{login_id}", include_in_schema=False, response_model=None)
    def go(login_id: str, request: Request) -> RedirectResponse | HTMLResponse:
        attempt = of(request).sign_ins.attempt(login_id)
        if attempt is None or attempt.status != "pending" or attempt.url is None:
            return _page("This sign-in link expired", "Start again from Enzo.", link=_BACK)
        return RedirectResponse(attempt.url, status_code=302, headers=_NO_STORE)

    return router


#: The pages' one link (a sign-in has no account page of Enzo's own to point at).
_BACK = (
    "https://github.com/Atishay8192261/Enzo/blob/main/docs/connectors/custom-mcp.md",
    "About connectors",
)


def _found[T](out: T | None, name: str) -> T:
    if out is None:
        raise HTTPException(404, f"no connector called {name}")
    return out


def _spec(body: ConnectorIn) -> ServerSpec:
    return ServerSpec(**body.model_dump(exclude={"key", "reads", "login_id", "add"}))


def _key(body: ConnectorIn) -> str | None:
    key = body.key.get_secret_value().strip() if body.key else ""
    return key or None
