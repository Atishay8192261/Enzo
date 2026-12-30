"""Connect, list, check and disconnect the user's accounts.

Two kinds of account share one flow (key checked first, then kept in the vault, ADR 0009):

- **model providers** (Anthropic, OpenAI, …), from ``brains.toml``: they unlock models;
- **services** a tool uses (e.g. Tavily for web search): they unlock or extend tools.

Some accounts connect by signing in instead of a key: ChatGPT (ADR 0013), Google (ADR 0026),
GitHub (ADR 0073) and Tavily (ADR 0114).
"""

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import datetime

import httpx2
from pydantic import SecretStr

from enzo.accounts.chatgpt import PROVIDER as CHATGPT_PROVIDER
from enzo.accounts.chatgpt import ChatGPTSignIn
from enzo.accounts.github import HOME_PORT, GitHubApp, GitHubSignIn
from enzo.accounts.github import PROVIDER as GITHUB_PROVIDER
from enzo.accounts.google import PROVIDER as GOOGLE_PROVIDER
from enzo.accounts.google import ClientSource, GoogleClient, GoogleSignIn, describe_access
from enzo.accounts.revoke import Revocation
from enzo.accounts.store import ApiKeyCredential, Connection, CredentialStore
from enzo.accounts.vault import Vault, VaultUnavailableError
from enzo.brain.config import BrainConfig, BrainsConfig
from enzo.brain.errors import AuthError, BrainError
from enzo.brain.factory import Auth, PlanLogin
from enzo.connectors.custom import CustomError
from enzo.connectors.tavily import MCP_URL as TAVILY_MCP_URL
from enzo.connectors.tavily import PROVIDER as TAVILY_PROVIDER
from enzo.connectors.tavily import TavilySignIn
from enzo.tools.web import AccountSearch

type KeyChecker = Callable[[BrainConfig, str], Awaitable[None]]


class UnknownProviderError(KeyError):
    pass


class NotConnectedError(LookupError):
    pass


class EnvironmentKeyError(LookupError):
    """The key comes from an environment variable: only unsetting it disconnects."""


class SignInOnlyError(LookupError):
    """This account connects by signing in, never with a pasted key."""


class CheckFailedError(Exception):
    """A connection was checked live and does not (fully) work. The message says what failed."""


async def _no_key(_key: str) -> None:
    msg = "this account takes no key"
    raise SignInOnlyError(msg)


@dataclass(frozen=True, slots=True)
class Service:
    """A non-model account that a tool uses."""

    name: str
    #: Shown to the user: what connecting it does, e.g. "raises web search limits".
    purpose: str
    tools: tuple[str, ...]
    #: Where an opted-in environment key comes from; None for sign-in accounts.
    env_var: str | None
    check: Callable[[str], Awaitable[None]] = _no_key
    #: How it connects: "api_key", or a sign-in such as "google".
    methods: tuple[str, ...] = ("api_key",)


@dataclass(frozen=True, slots=True)
class ProviderStatus:
    provider: str
    connected: bool
    method: str | None
    connected_at: datetime | None
    methods: tuple[str, ...]
    models: tuple[str, ...]
    tools: tuple[str, ...] = ()
    purpose: str | None = None
    #: Tells accounts apart, e.g. the email of the ChatGPT account that is signed in.
    label: str | None = None
    #: Why a saved connection cannot be used now, and how to fix it; None when it can.
    problem: str | None = None
    #: Google only: whose sign-in app is used: Enzo's ("enzo", one click), the user's own
    #: ("yours") or one from the environment ("configured"). None when there is none yet and the
    #: user must set one up (ADR 0112).
    sign_in_app: ClientSource | None = None
    #: Signed in with Enzo's GitHub App: where the user chooses its repositories (ADR 0113).
    repositories_url: str | None = None
    #: GitHub only: signing in opens GitHub's page and comes back, with no code (ADR 0127).
    one_click: bool = False


#: A saved GitHub sign-in this Enzo cannot use (issue #233): it has no OAuth client ID.
GITHUB_NOT_CONFIGURED = (
    "Your GitHub sign-in is saved, but this Enzo has no GitHub OAuth client ID to use it. Set "
    "ENZO_GITHUB_CLIENT_ID and restart Enzo, or connect a personal access token: "
    "/login github token"
)

#: Ways of connecting that sign in at the provider: disconnecting also ends the session there.
SIGN_INS = frozenset({"chatgpt", "google", "github", "tavily"})


@dataclass(frozen=True, slots=True)
class SignedOut:
    """What disconnecting did, so each app can say it exactly (#47)."""

    #: How the account was connected ("api_key", "chatgpt", "google"); None: it was not.
    method: str | None
    #: Tells accounts apart, e.g. the signed-in email.
    label: str | None = None
    #: For a sign-in: what the provider said when Enzo ended it there.
    remote: Revocation | None = None


@dataclass(frozen=True, slots=True)
class Connected:
    connection: Connection
    #: The sign-in this key replaced, ended first (ChatGPT, for the OpenAI account).
    replaced: SignedOut | None = None


@dataclass(frozen=True, slots=True)
class _Account:
    """What every account has in common, whichever kind it is."""

    name: str
    env_var: str | None
    check: Callable[[str], Awaitable[None]]
    models: tuple[str, ...]
    tools: tuple[str, ...]
    purpose: str | None
    methods: tuple[str, ...] = ("api_key",)


class AccountsService:
    def __init__(
        self,
        config: BrainsConfig,
        store: CredentialStore | None,
        checker: KeyChecker,
        *,
        services: Mapping[str, Service] | None = None,
        on_change: Callable[[str], None] = lambda _provider: None,
        unavailable: str | None = None,
        env: Mapping[str, str] | None = None,
    ) -> None:
        self._store = store
        self._listeners = [on_change]
        self._unavailable = unavailable or "no credential vault"
        #: Environment keys, only when the user opted in (ENZO_USE_ENV_KEYS): then reported as
        #: connected with method "environment", so the app shows what it really uses (#24).
        self._env = env
        self._accounts = _accounts(config, checker, services or {})
        #: Sign in with ChatGPT, once the gateway enables it (it needs an HTTP client).
        self.chatgpt: ChatGPTSignIn | None = None
        #: Sign in with Google (Gmail, Calendar), once the gateway enables it.
        self.google: GoogleSignIn | None = None
        #: Sign in with GitHub (device flow), once enabled when ENZO_GITHUB_CLIENT_ID is set.
        self.github: GitHubSignIn | None = None
        self._github_configured = False
        #: Sign in with Tavily (web search limits), once the gateway enables it.
        self.tavily: TavilySignIn | None = None
        #: The live Gmail and Calendar check (the connectors supply it, §8.2).
        self._google_check: Callable[[], Awaitable[str]] | None = None

    def set_github_configured(self, configured: bool = True) -> None:
        """Advertise the ``github`` sign-in method when ENZO_GITHUB_CLIENT_ID is configured."""
        self._github_configured = configured

    def enable_github(
        self,
        client_id: str,
        http: httpx2.AsyncClient,
        *,
        app: GitHubApp | None = None,
        port: int = HOME_PORT,
    ) -> GitHubSignIn | None:
        """Turn on Sign in with GitHub. None without a vault or client ID. ``app``: Enzo's own
        GitHub App, when the client ID is its. ``port``: where this gateway answers."""
        cleaned = client_id.strip()
        if not cleaned or GITHUB_PROVIDER not in self._accounts:
            return None
        self._github_configured = True
        if self._store is None:
            return None
        self.github = GitHubSignIn(
            self._store,
            cleaned,
            http,
            app=app,
            port=port,
            on_change=lambda: self._changed(GITHUB_PROVIDER),
        )
        return self.github

    def enable_google(
        self,
        http: httpx2.AsyncClient,
        *,
        configured: GoogleClient | None = None,
        shipped: GoogleClient | None = None,
        check: Callable[[], Awaitable[str]] | None = None,
    ) -> GoogleSignIn | None:
        """Turn on Sign in with Google. None without a vault (tokens must live in one)."""
        if self._store is None or GOOGLE_PROVIDER not in self._accounts:
            return None
        self.google = GoogleSignIn(
            self._store,
            http,
            configured=configured,
            shipped=shipped,
            on_change=lambda: self._changed(GOOGLE_PROVIDER),
        )
        self._google_check = check
        return self.google

    def enable_tavily(self, base: str, *, url: str = TAVILY_MCP_URL) -> TavilySignIn | None:
        """Turn on Sign in with Tavily. None without a vault. ``base``: the gateway's address;
        ``url``: another MCP server, for tests."""
        if self._store is None or TAVILY_PROVIDER not in self._accounts:
            return None
        self.tavily = TavilySignIn(
            self._store, base, url=url, on_change=lambda: self._changed(TAVILY_PROVIDER)
        )
        return self.tavily

    def tavily_search(self) -> AccountSearch | None:
        """Web search as the signed-in Tavily account, or None when not signed in."""
        if self.tavily is None or not self.tavily.signed_in():
            return None
        return self.tavily.search

    def set_google_check(self, check: Callable[[], Awaitable[str]]) -> None:
        self._google_check = check

    def enable_chatgpt(self, host: str, http: httpx2.AsyncClient) -> ChatGPTSignIn | None:
        """Turn on Sign in with ChatGPT for the OpenAI account. None without a vault."""
        if self._store is None or CHATGPT_PROVIDER not in self._accounts:
            return None
        self.chatgpt = ChatGPTSignIn(
            self._store, host, http, on_change=lambda: self._changed(CHATGPT_PROVIDER)
        )
        return self.chatgpt

    def on_change(self, listener: Callable[[str], None]) -> None:
        """Called with the provider name whenever its connection changes."""
        self._listeners.append(listener)

    def _changed(self, provider: str) -> None:
        if provider == TAVILY_PROVIDER and self.tavily is not None:
            self.tavily.forget()
        for listener in self._listeners:
            listener(provider)

    def status(self) -> list[ProviderStatus]:
        connections = self._store.connections() if self._store else {}
        out = []
        github_app = self.github_app()
        for name, account in self._accounts.items():
            c = connections.get(name)
            from_env = c is None and self._env_key(account) is not None
            out.append(
                ProviderStatus(
                    provider=name,
                    connected=c is not None or from_env,
                    method=c.method if c else ("environment" if from_env else None),
                    connected_at=c.connected_at if c else None,
                    methods=self._methods(name),
                    models=account.models,
                    tools=account.tools,
                    purpose=(
                        describe_access(c.scopes)
                        if c and c.method == "google" and c.scopes is not None
                        else account.purpose
                    ),
                    label=c.label if c else None,
                    problem=self.problem(name),
                    sign_in_app=self._sign_in_app(name),
                    repositories_url=(
                        github_app.install_url if name == GITHUB_PROVIDER and github_app else None
                    ),
                    one_click=(
                        name == GITHUB_PROVIDER
                        and self.github is not None
                        and self.github.one_click
                    ),
                )
            )
        return out

    def _sign_in_app(self, provider: str) -> ClientSource | None:
        found = self.google.client() if provider == GOOGLE_PROVIDER and self.google else None
        return found[1] if found else None

    def problem(self, provider: str) -> str | None:
        """Why a saved connection cannot be used now, and how to fix it, without asking the
        provider: a GitHub sign-in kept from a run that had a client ID this one lacks."""
        if (
            provider == GITHUB_PROVIDER
            and self.github is None
            and self._signed_in_with("github", provider)
        ):
            return GITHUB_NOT_CONFIGURED
        return None

    async def connect_api_key(self, provider: str, api_key: str) -> Connected:
        """Check the key with the provider first; save it only if it works (§8.2). A key for an
        account signed in with ChatGPT replaces that sign-in, which is ended with OpenAI first."""
        account = self._account(provider)
        if "api_key" not in account.methods:
            msg = f"{provider} connects by signing in: /login {provider}"
            raise SignInOnlyError(msg)
        store = self._require_store()
        credential = ApiKeyCredential(api_key=SecretStr(api_key.strip()))
        await account.check(credential.api_key.get_secret_value())
        if provider == GITHUB_PROVIDER and self.github is not None:
            self.github.cancel_pending()
        replaced = None
        before = store.connections().get(provider)
        if before is not None and before.method in SIGN_INS:
            replaced = SignedOut(before.method, before.label, await self._end_sign_in(before))
        connection = store.connect(provider, credential)
        self._changed(provider)
        return Connected(connection, replaced)

    async def sign_out(self, provider: str) -> SignedOut:
        """Disconnect, saying exactly what happened (#47): a key is deleted here; a sign-in is
        also ended with the provider first, and its tokens are forgotten here whatever it said."""
        account = self._account(provider)
        store = self._require_store()
        if provider == GITHUB_PROVIDER and self.github is not None:
            self.github.cancel_pending()
        connection = store.connections().get(provider)
        if connection is None:
            if self._env_key(account) is not None:
                msg = f"{provider}'s key comes from {account.env_var}: unset it to disconnect"
                raise EnvironmentKeyError(msg)
            return SignedOut(method=None)  # already signed out: nothing to do, nothing claimed
        remote = await self._end_sign_in(connection) if connection.method in SIGN_INS else None
        self.disconnect(provider)
        return SignedOut(connection.method, connection.label, remote)

    async def _end_sign_in(self, connection: Connection) -> Revocation:
        """Revoke a sign-in at its provider. Without the sign-in feature there was no way to."""
        if connection.method == "chatgpt" and self.chatgpt is not None:
            return await self.chatgpt.sign_out()
        if connection.method == "google" and self.google is not None:
            return await self.google.sign_out()
        if connection.method == "github" and self.github is not None:
            return await self.github.sign_out()
        return Revocation("not_confirmed")

    def disconnect(self, provider: str) -> None:
        account = self._account(provider)
        store = self._require_store()
        if provider == GITHUB_PROVIDER and self.github is not None:
            self.github.cancel_pending()
        if provider not in store.connections() and self._env_key(account) is not None:
            msg = f"{provider}'s key comes from {account.env_var}: unset it to disconnect"
            raise EnvironmentKeyError(msg)
        store.disconnect(provider)
        self._changed(provider)

    async def check(self, provider: str) -> str | None:
        """Re-check a saved connection, e.g. after the key was revoked (spec §8.4). Returns what
        was checked, when there is more to say than "it works"."""
        account = self._account(provider)
        if self._signed_in_with("google", provider):
            if self._google_check is None:
                msg = "the Google connection cannot be checked yet"
                raise NotConnectedError(msg)
            return await self._google_check()
        if self._signed_in_with("github", provider):
            if self.github is None:
                raise CheckFailedError(GITHUB_NOT_CONFIGURED)
            try:
                return await self.github.check()
            except AuthError as exc:
                raise CheckFailedError(str(exc)) from exc
            except BrainError as exc:
                msg = (
                    f"Could not reach GitHub to check the sign-in ({exc.kind}). "
                    "Nothing was checked."
                )
                raise CheckFailedError(msg) from exc
        if self._signed_in_with("tavily", provider) and self.tavily is not None:
            try:
                await self.tavily.check()
            except CustomError as exc:
                raise CheckFailedError(str(exc)) from exc
            return None
        if "api_key" not in account.methods:
            msg = f"{provider} is not connected"
            raise NotConnectedError(msg)
        if self._signed_in_with_chatgpt(provider) and self.chatgpt is not None:
            # Renews the token if it is due (a refused renewal raises AuthError), then re-reads
            # which models the plan includes.
            token = await self.chatgpt.access_token()
            models = await self.chatgpt.plan_models(token)
            if models is not None:
                self._require_store().set_models(provider, models)
                self._changed(provider)
            return None
        key = self._require_store().api_key(provider) or self._env_key(account)
        if key is None:
            msg = f"{provider} is not connected"
            raise NotConnectedError(msg)
        await account.check(key)
        return None

    def connected(self, provider: str) -> bool:
        """From the non-secret index: routing asks often, and must not read the vault for it."""
        return self._store is not None and provider in self._store.connections()

    def usable(self, cfg: BrainConfig) -> bool:
        """Connected, and the model is one the account may use (a plan lists its models)."""
        if self._store is None:
            return False
        connection = self._store.connections().get(cfg.provider_name)
        if connection is None:
            return False
        return connection.models is None or cfg.model in connection.models

    def auth(self, provider: str) -> Auth | None:
        """How this provider is paid for: the ChatGPT plan when signed in, else an API key."""
        if self._signed_in_with_chatgpt(provider) and self.chatgpt is not None:
            return PlanLogin(self.chatgpt.access_token)
        return self.api_key(provider)

    def _signed_in_with_chatgpt(self, provider: str) -> bool:
        return self._signed_in_with("chatgpt", provider)

    def _signed_in_with(self, method: str, provider: str) -> bool:
        if self._store is None:
            return False
        connection = self._store.connections().get(provider)
        return connection is not None and connection.method == method

    def _methods(self, provider: str) -> tuple[str, ...]:
        if provider == CHATGPT_PROVIDER and self.chatgpt is not None:
            return ("chatgpt", "api_key")
        if provider == GITHUB_PROVIDER and (self.github is not None or self._github_configured):
            return ("github", "api_key")
        if provider == TAVILY_PROVIDER and self.tavily is not None:
            return ("tavily", "api_key")
        return self._account(provider).methods

    def github_app(self) -> GitHubApp | None:
        """Enzo's GitHub App, when it is what connects GitHub now."""
        if self.github is None or not self._signed_in_with("github", GITHUB_PROVIDER):
            return None
        return self.github.app()

    async def github_token(self) -> str | None:
        """A valid GitHub token (renewing an OAuth sign-in if due), or None when disconnected."""
        if self._signed_in_with("github", GITHUB_PROVIDER):
            if self.github is None:
                return None
            return await self.github.access_token()
        return self.api_key(GITHUB_PROVIDER)

    @property
    def vault(self) -> Vault | None:
        """Where other secrets go (a connector the user added, ADR 0062); None without one."""
        return self._store.vault if self._store else None

    def api_key(self, provider: str) -> str | None:
        """The connected account's key, else (opted in only) the environment's."""
        stored = self._store.api_key(provider) if self._store else None
        account = self._accounts.get(provider)
        return stored or (self._env_key(account) if account else None)

    def _env_key(self, account: _Account) -> str | None:
        if self._env is None or account.env_var is None:
            return None
        return self._env.get(account.env_var) or None

    def _account(self, provider: str) -> _Account:
        account = self._accounts.get(provider)
        if account is None:
            raise UnknownProviderError(provider)
        return account

    def _require_store(self) -> CredentialStore:
        if self._store is None:
            raise VaultUnavailableError(self._unavailable)
        return self._store


def _accounts(
    config: BrainsConfig, checker: KeyChecker, services: Mapping[str, Service]
) -> dict[str, _Account]:
    """Model providers in catalog order (one representative brain each), then services."""
    out: dict[str, _Account] = {}
    for cfg in config.brains.values():
        name = cfg.provider_name
        if name in out:
            continue
        models = tuple(b.model for b in config.brains.values() if b.provider_name == name)

        async def check(key: str, cfg: BrainConfig = cfg) -> None:
            await checker(cfg, key)

        out[name] = _Account(name, cfg.api_key_env, check, models, (), None)
    for name, service in services.items():
        if name in out:
            msg = f"service {name!r} clashes with a model provider of the same name"
            raise ValueError(msg)
        out[name] = _Account(
            name,
            service.env_var,
            service.check,
            (),
            service.tools,
            service.purpose,
            service.methods,
        )
    return out
