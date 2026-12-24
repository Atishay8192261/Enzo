"""Sign in to Tavily, so web search needs no pasted key (ADR 0114).

Web search works with no Tavily account at all; an account raises its limits. Tavily offers a
sign-in only on its MCP server, so a signed-in Enzo searches through that server's
``tavily_search`` and nothing else there: the brain still sees one tool, ``web_search``.

The sign-in is the one every MCP server uses (``connectors.sign_in``, ADR 0098): Enzo registers
itself, the user signs in on Tavily's page, and the tokens are kept in the vault as this account's
credential, renewed when due.
"""

import json
import logging
import re
from collections.abc import Callable
from typing import Any

from pydantic import SecretStr

from enzo.accounts.store import CredentialStore, TavilyCredential
from enzo.connectors.custom import CustomError, ServerSpec, client_factory, list_tools
from enzo.connectors.mcp import ConnectorError, McpConnector, McpResult, McpServer
from enzo.connectors.sign_in import Attempt, Provider, SignIns, SignInStorage, saved_provider
from enzo.tools.web import SearchHit, SearchParams, SearchResults, WebToolError, citation

log = logging.getLogger("enzo.connectors.tavily")

PROVIDER = "tavily"
#: Tavily's MCP server; signing in needs no key in the address (docs.tavily.com, 2026-12-22).
MCP_URL = "https://mcp.tavily.com/mcp"
CALLBACK_PATH = "/auth/tavily/callback"
SEARCH = "tavily_search"
SIGN_IN_AGAIN = "Your Tavily sign-in has ended: run /logout tavily, and search goes on without it"

SERVER = McpServer(
    name=PROVIDER,
    label="Tavily",
    allow=frozenset({SEARCH}),
    login="/login tavily",
    reconnect="sign in again with",
    # Its plan limits (HTTP 432 and 433 on its API) reach us as an error's words.
    rate_limit_phrases=("usage limit", "exceeds your plan"),
)

#: One result in the text form of Tavily's own MCP server (tavily-ai/tavily-mcp, 2026-12-22).
_ENTRY = re.compile(
    r"^Title: (?P<title>[^\n]*)\n(?:ID: [^\n]*\n)?URL: (?P<url>https?://\S+)\n"
    r"Content: (?P<content>.*?)(?=\n(?:Raw Content|Favicon): |\n+Title: |\n+Images:|\Z)",
    re.MULTILINE | re.DOTALL,
)


class TavilySignIn:
    """The sign-in attempts, the saved sign-in, and searching with it."""

    def __init__(
        self,
        store: CredentialStore,
        base: str,
        *,
        url: str = MCP_URL,
        on_change: Callable[[], None] = lambda: None,
    ) -> None:
        """``base``: the gateway's own address, where the browser comes back to."""
        self._store = store
        self._spec = ServerSpec(name=PROVIDER, url=url, sign_in=True)
        self._sign_ins = SignIns(base + CALLBACK_PATH)
        self._on_change = on_change
        #: Kept between searches: a pause after a rate limit must outlive one search.
        self._live: McpConnector | None = None

    async def start(self) -> Attempt:
        """A CustomError when Tavily cannot be reached or names no sign-in page."""
        return await self._sign_ins.start(self._spec, self._connector, keep=self._save)

    def attempt(self, login_id: str) -> Attempt | None:
        return self._sign_ins.attempt(login_id)

    async def cancel(self, login_id: str) -> Attempt | None:
        return await self._sign_ins.cancel(login_id)

    async def finish(self, params: dict[str, str]) -> Attempt | None:
        """The browser came back. The account is saved by the attempt itself (``_save``), whether
        or not the app or the browser still waits."""
        return await self._sign_ins.finish(params)

    async def _save(self, attempt: Attempt) -> None:
        if not attempt.tools:
            msg = "Tavily signed you in but offers no search there. Use a key for now."
            raise CustomError(msg)
        attempt.message = "Signed in with Tavily: web search uses your account's limits now."
        self._store.connect(PROVIDER, _credential(attempt.storage.dump()))
        self._live = None
        self._on_change()

    def signed_in(self) -> bool:
        connection = self._store.connections().get(PROVIDER)
        return connection is not None and connection.method == "tavily"

    def forget(self) -> None:
        """The account changed or was disconnected: the next use reads it again."""
        self._live = None

    async def check(self) -> None:
        """Reach Tavily with the saved sign-in; a CustomError says what is wrong."""
        self._live = None  # also ends a pause: the user asked to try again
        if not await list_tools(self._saved(), None):
            msg = "Tavily offers no search on this account"
            raise CustomError(msg)

    async def search(self, params: SearchParams) -> SearchResults | None:
        """Search as the signed-in account. None when the answer cannot be read, so the caller
        can search without the account."""
        try:
            result = await self._saved().call(SEARCH, _arguments(params))
        except ConnectorError as exc:
            # Never Tavily's own words: a tool error is not fenced as outside text (§12.4).
            log.warning("tavily.search_failed", extra={"stop": exc.stop})
            if exc.stop == "auth":
                raise WebToolError(SIGN_IN_AGAIN) from exc
            if exc.stop == "rate_limited":
                msg = "web search limit reached on your Tavily account; try again later"
                raise WebToolError(msg) from exc
            msg = "the search service failed"
            raise WebToolError(msg) from exc
        hits = read_hits(result)
        if hits is None:
            log.warning("tavily.unreadable")
            return None
        return SearchResults(query=params.query, results=hits[: params.max_results])

    async def close(self) -> None:
        await self._sign_ins.close()

    def _connector(self, auth: Provider) -> McpConnector:
        factory = client_factory(self._spec, None, auth=auth)
        return McpConnector(SERVER, factory, secrets=auth.secrets)

    def _saved(self) -> McpConnector:
        if self._live is None:
            credential = self._store.credential(PROVIDER)
            if not isinstance(credential, TavilyCredential):
                raise CustomError(SIGN_IN_AGAIN)
            storage = SignInStorage(credential.session.get_secret_value(), self._keep)
            auth = saved_provider(
                self._spec, self._sign_ins.callback_url, storage, again=SIGN_IN_AGAIN
            )
            self._live = self._connector(auth)
        return self._live

    def _keep(self, session: str) -> None:
        """Renewed tokens. Not after a sign-out: a search still running must not bring it back."""
        if self.signed_in():
            self._store.replace(PROVIDER, _credential(session))


def _credential(session: str) -> TavilyCredential:
    return TavilyCredential(session=SecretStr(session))


def _arguments(params: SearchParams) -> dict[str, Any]:
    out: dict[str, Any] = {
        "query": params.query,
        "max_results": params.max_results,
        # Its MCP tool knows no "finance" topic.
        "topic": "general" if params.topic == "finance" else params.topic,
        "search_depth": "basic",
    }
    if params.time_range:
        out["time_range"] = params.time_range
    return out


def read_hits(result: McpResult) -> list[SearchHit] | None:
    """The results, sent as data, as JSON text or as Tavily's own text form; None: none of them.
    Servers built with the MCP SDK also wrap a tool's text as ``{"result": text}``."""
    wrapped = result.data.get("result") if isinstance(result.data, dict) else None
    for sent in (result.data, wrapped, result.text):
        data: Any = _json(sent) if isinstance(sent, str) else sent
        if isinstance(data, dict) and isinstance(data.get("results"), list):
            return [
                _hit(r.get("title"), r["url"], r.get("content"))
                for r in data["results"]
                if isinstance(r, dict) and isinstance(r.get("url"), str)
            ]
    found = [_hit(m["title"], m["url"], m["content"]) for m in _ENTRY.finditer(result.text)]
    if found or result.text.strip().endswith("Detailed Results:"):
        return found
    return None


def _json(text: str) -> Any:  # noqa: ANN401 - whatever the server sent
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def _hit(title: object, url: str, content: object) -> SearchHit:
    return SearchHit(
        title=str(title or url),
        url=url,
        snippet=str(content or "").strip(),
        cite=citation(url),
    )
