"""Provider account endpoints: connect, disconnect and check the user's own accounts.

Secrets go in and never come out: responses, errors and logs carry no key.
"""

import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, params
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from enzo.accounts import shipped
from enzo.accounts.check import check_api_key, check_tavily_key
from enzo.accounts.service import (
    AccountsService,
    CheckFailedError,
    EnvironmentKeyError,
    NotConnectedError,
    Service,
    SignedOut,
    SignInOnlyError,
    UnknownProviderError,
)
from enzo.accounts.store import CredentialStore
from enzo.accounts.vault import VaultCorruptError, VaultUnavailableError, open_vault
from enzo.brain.config import BrainsConfig
from enzo.brain.errors import AuthError, BrainError, KeyAdviceError
from enzo.config import Settings
from enzo.connectors.github import check_github_token
from enzo.connectors.maps import check_maps_key

log = logging.getLogger("enzo.gateway.connections")


def get_accounts(request: Request) -> AccountsService:
    accounts: AccountsService = request.app.state.accounts
    return accounts


AccountsDep = Annotated[AccountsService, Depends(get_accounts)]


class ApiKeyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    api_key: str = Field(min_length=8, max_length=512, repr=False)


class ConnectionOut(BaseModel):
    """Never includes the secret."""

    provider: str
    connected: bool
    method: str | None
    connected_at: str | None
    methods: list[str]
    models: list[str]
    #: Services (not model providers) list the tools they unlock instead of models.
    tools: list[str]
    purpose: str | None
    #: Tells accounts apart, e.g. the signed-in ChatGPT account's email.
    label: str | None
    #: Why a saved connection cannot be used now, and how to fix it (issue #233).
    problem: str | None = None
    #: Google only: whose sign-in app is used, "enzo" (one click), "yours" or "configured" (the
    #: environment's); None: not set up.
    sign_in_app: Literal["enzo", "yours", "configured"] | None = None
    #: Signed in with Enzo's GitHub App: the page where the user chooses its repositories.
    repositories_url: str | None = None
    #: GitHub: signing in opens GitHub's page and comes back to Enzo, with no code to type.
    one_click: bool = False


class DisconnectOut(BaseModel):
    """What disconnecting did, as facts: each app words it for its own screen (#47)."""

    #: How the account was connected: "api_key", "chatgpt", "google", "github",
    #: "tavily"; None: not connected.
    method: str | None
    #: The signed-in account, e.g. its email.
    label: str | None
    #: For a sign-in (not a key): "confirmed" (the provider ended the session), "already_ended"
    #: (the provider said it no longer worked), "not_confirmed" (no yes from the provider: Enzo
    #: forgot the tokens anyway, and the user can end it in the provider's settings).
    remote_sign_out: Literal["confirmed", "already_ended", "not_confirmed"] | None
    #: Why it was not confirmed: "unavailable" (no answer or a server error, after retries) or
    #: "refused" (the provider said no); None when there was no way to ask.
    remote_failure: Literal["unavailable", "refused"] | None

    @classmethod
    def of(cls, out: SignedOut) -> "DisconnectOut":
        return cls(
            method=out.method,
            label=out.label,
            remote_sign_out=out.remote.outcome if out.remote else None,
            remote_failure=out.remote.failure if out.remote else None,
        )


class ConnectOut(BaseModel):
    #: The sign-in this key replaced (ChatGPT, for the OpenAI account), ended first.
    replaced: DisconnectOut | None


class CheckOut(BaseModel):
    ok: bool
    detail: str | None = None


#: Accounts that tools use, besides model providers. Web search works without one (keyless).
SERVICES = {
    "tavily": Service(
        name="tavily",
        purpose="optional: raises web search limits (search works without it)",
        tools=("web_search",),
        env_var="TAVILY_API_KEY",
        check=check_tavily_key,
    ),
    "github": Service(
        name="github",
        purpose="issues, pull requests, CI and releases on your repos",
        tools=("github",),
        env_var="GITHUB_TOKEN",
        check=check_github_token,
    ),
    "maps": Service(
        name="maps",
        purpose="optional: places, routes and weather from Google Maps (your own Maps key)",
        tools=("maps",),
        env_var="GOOGLE_MAPS_API_KEY",
        check=check_maps_key,
    ),
    "google": Service(
        name="google",
        purpose=(
            "Gmail, Google Calendar and Google Drive: read, send, schedule and save files (sign "
            "in with Google)"
        ),
        tools=("gmail", "calendar", "drive"),
        env_var=None,
        methods=("google",),
    ),
}


def build_accounts(cfg: Settings, config: BrainsConfig) -> AccountsService:
    """Accounts on the real vault; without one, connection endpoints explain how to get one."""
    key = cfg.vault_key.get_secret_value() if cfg.vault_key else None
    env = os.environ if cfg.use_env_keys else None
    github_configured = bool((cfg.github_client_id or "").strip() or shipped.GITHUB_APP)
    try:
        # No keychain (Linux, WSL): a private key file is made, with a warning (ADR 0009).
        vault = open_vault(cfg.config_dir, key, make_key=True)
    except VaultUnavailableError as exc:
        accounts = AccountsService(
            config,
            None,
            check_api_key,
            services=SERVICES,
            unavailable=str(exc),
            env=env,
        )
        accounts.set_github_configured(github_configured)
        return accounts
    store = CredentialStore(vault, cfg.config_dir / "connections.json")
    try:
        if "telegram" in store.connections():  # removed 2026-12-05: its saved bot token goes too
            store.disconnect("telegram")
    except (OSError, ValidationError):  # a broken index must not stop Enzo starting
        log.warning("accounts.telegram_cleanup_failed")
    accounts = AccountsService(
        config,
        store,
        check_api_key,
        services=SERVICES,
        env=env,
    )
    accounts.set_github_configured(github_configured)
    return accounts


def connection_routes(auth: params.Depends) -> APIRouter:
    """The ``/connections`` endpoints, behind the gateway's auth dependency."""
    router = APIRouter(prefix="/connections", dependencies=[auth])

    @router.get("")
    def connections(a: AccountsDep) -> list[ConnectionOut]:
        return [
            ConnectionOut(
                provider=s.provider,
                connected=s.connected,
                method=s.method,
                connected_at=s.connected_at.isoformat() if s.connected_at else None,
                methods=list(s.methods),
                models=list(s.models),
                tools=list(s.tools),
                purpose=s.purpose,
                label=s.label,
                problem=s.problem,
                sign_in_app=s.sign_in_app,
                repositories_url=s.repositories_url,
                one_click=s.one_click,
            )
            for s in a.status()
            # On its way out (ADR 0130): listed only so that whoever connected it can sign out.
            if s.provider != "tavily" or s.connected
        ]

    @router.put("/{provider}")
    async def connect(provider: str, body: ApiKeyIn, a: AccountsDep) -> ConnectOut:
        with account_errors(provider):
            connected = await a.connect_api_key(provider, body.api_key)
        replaced = connected.replaced
        return ConnectOut(replaced=DisconnectOut.of(replaced) if replaced else None)

    @router.delete("/{provider}")
    async def disconnect(provider: str, a: AccountsDep) -> DisconnectOut:
        with account_errors(provider):
            return DisconnectOut.of(await a.sign_out(provider))

    @router.post("/{provider}/check")
    async def check(provider: str, a: AccountsDep) -> CheckOut:
        try:
            with account_errors(provider):
                detail = await a.check(provider)
        except HTTPException as exc:
            if exc.status_code in (422, 502):
                return CheckOut(ok=False, detail=str(exc.detail))
            raise
        return CheckOut(ok=True, detail=detail)

    return router


#: Accounts as people write them.
_NAMES = {
    "anthropic": "Anthropic",
    "openai": "OpenAI",
    "xai": "xAI",
    "moonshot": "Moonshot",
    "gemini": "Gemini",
    "tavily": "Tavily",
    "github": "GitHub",
    "google": "Google",
    "maps": "Google Maps",
}


@contextmanager
def account_errors(provider: str) -> Iterator[None]:
    """Plain, actionable errors. Messages never contain the key."""
    name = _NAMES.get(provider, provider)
    try:
        yield
    except UnknownProviderError as exc:
        raise HTTPException(404, f"unknown provider {provider!r}") from exc
    except NotConnectedError as exc:
        raise HTTPException(409, f"{name} is not connected: run /login {provider}") from exc
    except (EnvironmentKeyError, SignInOnlyError) as exc:
        raise HTTPException(409, str(exc)) from exc
    except CheckFailedError as exc:
        raise HTTPException(502, str(exc)) from exc
    except VaultUnavailableError as exc:
        raise HTTPException(503, str(exc)) from exc
    except VaultCorruptError as exc:
        raise HTTPException(500, str(exc)) from exc
    except KeyAdviceError as exc:
        raise HTTPException(422, str(exc)) from exc
    except AuthError as exc:
        raise HTTPException(422, f"{name} rejected this key") from exc
    except BrainError as exc:
        raise HTTPException(502, f"could not check the key with {name} ({exc.kind})") from exc
