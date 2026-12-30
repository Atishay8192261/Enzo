"""Sign in to an MCP server instead of pasting a key (ADR 0098).

The ``mcp`` SDK's ``OAuthClientProvider`` does the protocol (discovery, registration, PKCE,
refresh). Enzo supplies three things:

- where the tokens are kept: one JSON entry in the vault (``SignInStorage``), saved the moment the
  provider gets a new token, never in ``mcp-servers.json``;
- what to do with the sign-in link: an attempt (like Google's, ADR 0026) records the authorization
  address, and the browser reaches it through a short local link;
- how the code comes back: the gateway's callback route hands it to the waiting provider.

A saved server never opens a browser: when it would need the person again, it stops with "sign in
again" (``/connectors check`` starts a new attempt).
"""

import asyncio
import contextlib
import logging
import secrets
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal
from urllib.parse import parse_qs, urlsplit

import httpx2
from mcp.client.auth import OAuthClientProvider
from mcp.shared.auth import (
    AuthorizationCodeResult,
    OAuthClientInformationFull,
    OAuthClientMetadata,
    OAuthMetadata,
    OAuthToken,
    ProtectedResourceMetadata,
)
from pydantic import AnyUrl, BaseModel, ValidationError

from enzo.connectors.custom import CustomError, ServerSpec, _safe_url, list_tools
from enzo.connectors.mcp import McpConnector, is_page, passes
from enzo.tools.registry import Tool

log = logging.getLogger("enzo.connectors.sign_in")

#: Where the browser comes back to (on the gateway, which has no bearer token for it).
CALLBACK_PATH = "/auth/mcp/callback"
#: An attempt expires after this long (the person has that long to sign in).
ATTEMPT_TTL_S = 10 * 60
#: How long the start waits for the server to name its sign-in page.
DISCOVERY_TIMEOUT_S = 20.0


class _Held(BaseModel):
    tokens: OAuthToken | None = None
    client: OAuthClientInformationFull | None = None
    #: When the access token runs out (the SDK forgets this over a restart).
    expires_at: float | None = None
    #: What the service said about itself when the person signed in: where to renew, and for what
    #: (the SDK forgets these too, and would guess the address).
    server: OAuthMetadata | None = None
    resource: ProtectedResourceMetadata | None = None


class SignInStorage:
    """The SDK's ``TokenStorage``: tokens and the registered client as one JSON text. With
    ``save`` (the vault), every change is written at once; without, it is held in memory."""

    def __init__(self, held: str | None = None, save: Callable[[str], None] | None = None) -> None:
        self._held = _Held.model_validate_json(held) if held else _Held()
        self._save = save
        #: Tokens replaced lately: a slow answer may still name one.
        self._replaced: deque[str] = deque(maxlen=6)

    def dump(self) -> str:
        return self._held.model_dump_json(exclude_none=True)

    def _changed(self) -> None:
        if self._save is not None:
            self._save(self.dump())

    async def get_tokens(self) -> OAuthToken | None:
        tokens = self._held.tokens
        if tokens and self._held.expires_at is not None and time.time() >= self._held.expires_at:
            # The SDK refreshes before a request only when it sees no valid access token, and it
            # cannot tell an old one from the last run: hand it the refresh token alone.
            return tokens.model_copy(update={"access_token": ""})
        return tokens

    def secrets(self) -> list[str]:
        """What must never be shown: the tokens now, the ones just replaced, and the client's
        secret if the service gave one."""
        now = self._held.tokens
        client = self._held.client
        return [
            s
            for s in (
                *((now.access_token, now.refresh_token) if now else ()),
                client.client_secret if client else None,
                *self._replaced,
            )
            if s
        ]

    async def set_tokens(self, tokens: OAuthToken) -> None:
        if (old := self._held.tokens) is not None:
            self._replaced += [t for t in (old.access_token, old.refresh_token) if t]
        self._held.tokens = tokens
        self._held.expires_at = time.time() + tokens.expires_in if tokens.expires_in else None
        self._changed()

    @property
    def expires_at(self) -> float | None:
        return self._held.expires_at

    @property
    def service(self) -> tuple[OAuthMetadata | None, ProtectedResourceMetadata | None]:
        return self._held.server, self._held.resource

    def set_service(
        self, server: OAuthMetadata | None, resource: ProtectedResourceMetadata | None
    ) -> None:
        self._held.server, self._held.resource = server, resource
        self._changed()

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        return self._held.client

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        self._held.client = client_info
        self._changed()


class Provider(OAuthClientProvider):
    """The SDK's provider, for a sign-in that must last:

    - loaded from the vault, it knows when the access token runs out and where to renew it (the
      SDK keeps neither, so the first token to run out would end the sign-in);
    - only a real refusal ends it. The SDK forgets the sign-in whenever a refresh fails, also when
      the server is only down or busy: here that fails one request, and the next one tries again
      with the same tokens."""

    def __init__(
        self,
        url: str,
        metadata: OAuthClientMetadata,
        storage: SignInStorage,
        redirect: Callable[[str], Awaitable[None]],
        callback: Callable[[], Awaitable[AuthorizationCodeResult]],
    ) -> None:
        super().__init__(url, metadata, storage, redirect, callback)
        self._kept = storage

    def secrets(self) -> list[str]:
        return self._kept.secrets()

    def reload(self) -> None:
        """Read the vault again before the next request (a sign-in that ended may be back)."""
        self._initialized = False

    async def _initialize(self) -> None:
        await super()._initialize()
        context = self.context
        context.token_expiry_time = self._kept.expires_at
        server, resource = self._kept.service
        if server is not None:
            context.oauth_metadata = server
        if resource is not None:
            context.protected_resource_metadata = resource
            context.auth_server_url = self._select_authorization_server(
                [str(url) for url in resource.authorization_servers]
            )

    async def _handle_token_response(self, response: httpx2.Response) -> None:
        await super()._handle_token_response(response)
        self._kept.set_service(
            self.context.oauth_metadata, self.context.protected_resource_metadata
        )

    async def _handle_refresh_response(self, response: httpx2.Response) -> bool:
        await response.aread()
        # A web page was never the service: a Wi-Fi's or a proxy's page must not end the sign-in.
        if passes(response.status_code) or is_page(response):
            msg = "the server could not renew the sign-in right now"
            raise SignInUnavailableError(msg)
        if response.status_code == httpx2.codes.OK:
            try:
                OAuthToken.model_validate_json(response.content)
            except ValidationError:
                msg = "the server's answer to renewing the sign-in could not be read"
                raise SignInUnavailableError(msg) from None
        return await super()._handle_refresh_response(response)


class SignInUnavailableError(httpx2.TransportError):
    """The sign-in could not be renewed for now; it has not ended."""


def provider(
    url: str,
    callback_url: str,
    storage: SignInStorage,
    *,
    redirect: Callable[[str], Awaitable[None]],
    callback: Callable[[], Awaitable[AuthorizationCodeResult]],
) -> Provider:
    """Enzo as a public client with PKCE, registered by dynamic client registration."""
    metadata = OAuthClientMetadata(
        client_name="Enzo",
        redirect_uris=[AnyUrl(callback_url)],
        grant_types=["authorization_code", "refresh_token"],
        token_endpoint_auth_method="none",  # noqa: S106 - a public client: PKCE, no secret
    )
    return Provider(url, metadata, storage, redirect, callback)


def _not_signed_in(label: str, error: str | None) -> str:
    """Why the browser came back without a code (OAuth's error codes, RFC 6749 §4.1.2.1)."""
    if error in ("server_error", "temporarily_unavailable"):
        return f"{label} is having trouble right now, so nothing was connected. Try again later."
    if error in (None, "", "access_denied"):
        return "The sign-in was cancelled, so nothing was connected."
    return f"{label} refused the sign-in, so nothing was connected. Try again."


def saved_provider(
    spec: ServerSpec, callback_url: str, storage: SignInStorage, *, again: str | None = None
) -> Provider:
    """For a saved server in use: refreshes by itself, never opens a browser. ``again``: what to
    tell the user when only they can sign in again."""
    ended = again or f"sign in again: /connectors check {spec.name}"

    async def redirect(_url: str) -> None:
        raise CustomError(ended)

    async def callback() -> AuthorizationCodeResult:  # never reached: redirect stops first
        raise CustomError(ended)

    return provider(spec.url or "", callback_url, storage, redirect=redirect, callback=callback)


@dataclass
class Attempt:
    """One sign-in in progress."""

    id: str
    spec: ServerSpec
    started: float
    #: A saved server signing in again (its tokens are replaced when this ends well).
    again: bool
    storage: SignInStorage = field(default_factory=SignInStorage)
    status: Literal["pending", "connected", "failed"] = "pending"
    message: str | None = None
    #: The server's authorization page and the ``state`` it carries (set once, never shown).
    url: str | None = None
    state: str | None = None
    tools: list[Tool[Any, Any]] = field(default_factory=list)
    #: The code and state the browser brings back.
    code: asyncio.Future[AuthorizationCodeResult] = field(
        default_factory=lambda: asyncio.get_running_loop().create_future()
    )
    #: Set when the sign-in page is known, or the attempt ended without needing one.
    ready: asyncio.Event = field(default_factory=asyncio.Event)
    #: Set when the attempt ended.
    done: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task[None] | None = None
    #: The tokens are being kept (``keep``), or were.
    saving: bool = False
    #: Added when it ended well, with no Add to press (ADR 0120).
    added: bool = False
    #: Run once signed in, before the attempt says so (keep the tokens); a CustomError fails it.
    keep: Callable[["Attempt"], Awaitable[None]] | None = None

    async def redirect(self, url: str) -> None:
        if not _safe_url(url):  # the server chose it: never send the browser to javascript: etc.
            msg = "the server's sign-in page is not an https:// address, so Enzo will not open it"
            raise CustomError(msg)
        self.url = url
        self.state = parse_qs(urlsplit(url).query).get("state", [""])[0]
        self.ready.set()

    async def callback(self) -> AuthorizationCodeResult:
        return await self.code


type ConnectorFor = Callable[[Provider], McpConnector]


class SignIns:
    """The attempts in progress: started, finished by the browser's return, and forgotten."""

    def __init__(self, callback_url: str, *, clock: Callable[[], float] = time.monotonic) -> None:
        self.callback_url = callback_url
        self._clock = clock
        self._attempts: dict[str, Attempt] = {}

    def attempt(self, login_id: str) -> Attempt | None:
        self._forget_stale()
        return self._attempts.get(login_id)

    async def start(
        self,
        spec: ServerSpec,
        connector_for: ConnectorFor,
        *,
        again: bool = False,
        keep: Callable[[Attempt], Awaitable[None]] | None = None,
    ) -> Attempt:
        """Begin signing in: the attempt runs in the background, listing the tools through the
        SDK's provider. Returns once the server's sign-in page is known; a CustomError if the
        server could not be reached or asks for no sign-in."""
        self._forget_stale()
        attempt = Attempt(secrets.token_urlsafe(16), spec, self._clock(), again, keep=keep)
        auth = provider(
            spec.url or "",
            self.callback_url,
            attempt.storage,
            redirect=attempt.redirect,
            callback=attempt.callback,
        )
        attempt.task = asyncio.get_running_loop().create_task(
            self._run(attempt, connector_for(auth))
        )
        try:
            async with asyncio.timeout(DISCOVERY_TIMEOUT_S):
                await attempt.ready.wait()
        except TimeoutError:
            await self._end(attempt)
            msg = (
                f"{spec.label} did not name a sign-in page within {DISCOVERY_TIMEOUT_S:.0f} seconds"
            )
            raise CustomError(msg) from None
        if attempt.url is None:
            await self._end(attempt)
            if attempt.status == "failed":
                raise CustomError(attempt.message or "the sign-in did not start")
            msg = f"{spec.label} does not ask for a sign-in: add it without Sign in"
            raise CustomError(msg)
        self._attempts[attempt.id] = attempt
        return attempt

    async def _run(self, attempt: Attempt, connector: McpConnector) -> None:
        try:
            attempt.tools = await list_tools(connector, None, wait_s=ATTEMPT_TTL_S)
            if attempt.keep is not None:
                attempt.saving = True
                await attempt.keep(attempt)
            attempt.status = "connected"
        except CustomError as exc:
            attempt.status, attempt.message = "failed", str(exc)
        except asyncio.CancelledError:
            attempt.status, attempt.message = "failed", "The sign-in was stopped."
            raise
        finally:
            attempt.ready.set()
            attempt.done.set()

    async def finish(self, params: dict[str, str]) -> Attempt | None:
        """The browser came back. None for an unknown state (nothing is touched then). Each
        state is accepted once. Still "pending" when the service is slow: the attempt goes on, and
        only the browser stops waiting."""
        state = params.get("state", "")
        attempt = next(
            (
                a
                for a in self._attempts.values()
                if a.status == "pending"
                and not a.code.done()
                and a.state
                and secrets.compare_digest(a.state.encode(), state.encode())
            ),
            None,
        )
        if attempt is None:
            return None
        if params.get("error") is not None or not params.get("code"):
            attempt.code.set_exception(
                CustomError(_not_signed_in(attempt.spec.label, params.get("error")))
            )
        else:
            attempt.code.set_result(
                AuthorizationCodeResult(code=params["code"], state=state, iss=params.get("iss"))
            )
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(DISCOVERY_TIMEOUT_S):
                await attempt.done.wait()
        return attempt

    async def _end(self, attempt: Attempt) -> None:
        if attempt.task is not None and not attempt.task.done():
            attempt.task.cancel()
            await asyncio.gather(attempt.task, return_exceptions=True)

    async def close(self) -> None:
        for attempt in list(self._attempts.values()):
            await self._end(attempt)
        self._attempts.clear()

    async def cancel(self, login_id: str) -> Attempt | None:
        """The user changed their mind: a page left open in the browser connects nothing now. A
        finished sign-in that nothing used yet is forgotten, tokens and all. Too late when the
        tokens are being kept: the attempt then says how it ended."""
        attempt = self.attempt(login_id)
        if attempt is None:
            return None
        if attempt.saving:
            await attempt.done.wait()
        elif attempt.status == "pending":
            await self._end(attempt)
            attempt.status = "failed"
            attempt.message = "The sign-in was cancelled, so nothing was connected."
        elif attempt.status == "connected":
            self.forget(login_id)
        return attempt

    def forget(self, login_id: str) -> None:
        self._attempts.pop(login_id, None)

    def _forget_stale(self) -> None:
        cutoff = self._clock() - ATTEMPT_TTL_S
        for stale in [a for a in self._attempts.values() if a.started < cutoff]:
            del self._attempts[stale.id]
            if stale.task is not None:
                stale.task.cancel()
