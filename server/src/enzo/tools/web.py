"""Web tools: search and read pages as text (spec §7.2.2 Browser, §7.2.4 text-fetch mode).

- ``web_search`` uses Tavily. Without an account it uses Tavily's keyless mode (free,
  rate-limited); signing in with ``/login tavily`` (ADR 0114) or a key raises the limits. Only
  the query leaves the machine.
- ``read_page`` fetches the page itself (the URL is not sent to a third party) and keeps only the
  main text, or a PDF's text. A page that writes its text with scripts is opened in a hidden
  browser with no network of its own (ADR 0129, ``enzo.browser.reader``). It refuses private and
  internal addresses, so content met along the way cannot point Enzo at the user's router or a
  cloud metadata service (SSRF). A failed fetch says only that the fetch failed, never that the
  site is down (§7.2.4).

Both return outside content, fenced as untrusted data (§12.4).
"""

import asyncio
import contextlib
import functools
import ipaddress
import json
import operator
import re
import socket
import urllib.request
import warnings
from collections.abc import Awaitable, Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from itertools import islice
from textwrap import shorten
from typing import Any, ClassVar, Literal
from urllib.parse import unquote_plus, urljoin, urlsplit

import httpx2
from pydantic import BaseModel, ConfigDict, Field
from urllib3.exceptions import DependencyWarning

from enzo.tools.addresses import exact, without_hash
from enzo.tools.boundaries import FACE_REFUSAL, is_face_search_site
from enzo.tools.pinned import REFUSED, allow_private
from enzo.tools.registry import Outgoing, Tool, plain_words, tool

with warnings.catch_warnings():
    # trafilatura probes urllib3's optional SOCKS support on import, and urllib3 warns when
    # PySocks is absent. Enzo only parses HTML with trafilatura (it never fetches through it).
    warnings.filterwarnings("ignore", "SOCKS support in urllib3", DependencyWarning)
    import trafilatura

#: HTML is parsed here, never on the event loop: a big page takes seconds of CPU, and the whole
#: gateway (every chat, approval and stream) would wait for it (security review M15). Two at a
#: time, so pages read at once cannot take every worker thread.
PARSER = ThreadPoolExecutor(max_workers=2, thread_name_prefix="enzo-parse")


async def parsed[**P, T](work: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    """``work(*args)`` on the parser threads, so the event loop keeps answering meanwhile."""
    return await asyncio.get_running_loop().run_in_executor(
        PARSER, functools.partial(work, *args, **kwargs)
    )


TAVILY_SEARCH = "https://api.tavily.com/search"
USER_AGENT = "Enzo/0.1 (personal AI agent; reads pages on its user's request)"
MAX_PAGE_BYTES = 3_000_000
MAX_REDIRECTS = 5
TEXT_TYPES = ("text/html", "application/xhtml+xml", "text/plain")
PDF = "application/pdf"
#: What each kind of answer may weigh. A watch reads text only; ``read_page`` PDFs too.
TEXT_LIMITS: Mapping[str, int] = dict.fromkeys(TEXT_TYPES, MAX_PAGE_BYTES)
PAGE_LIMITS: Mapping[str, int] = {**TEXT_LIMITS, PDF: 20_000_000}
#: Less text than this, in a page with scripts, and the scripts probably write the rest.
THIN_CHARS = 400

type KeyLookup = Callable[[], str | None]
#: Searches as the signed-in Tavily account (ADR 0114); None: its answer could not be read.
type AccountSearch = Callable[["SearchParams"], Awaitable["SearchResults | None"]]


class WebToolError(Exception):
    """A plain-language failure the brain can relay. Never claims the site itself is down."""

    def __init__(self, message: str, *, status: int | None = None, unreached: bool = False) -> None:
        super().__init__(message)
        #: Nobody answered (no internet, no such host, a timeout): it says nothing about the page.
        self.unreached = unreached
        #: The site's HTTP status when it answered with an error (a watch stops on 429, §8.3).
        self.status = status


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SearchParams(_Params):
    query: str = Field(
        min_length=1,
        max_length=400,
        description=(
            "What to search the web for: the topic only. It goes to a search company, so never "
            "put the user's or their family's names, address, contact details, ID numbers or a "
            "private detail about them in it unless they asked: 'alcohol-free restaurants "
            "Austin', not 'restaurant for my pregnant wife'."
        ),
    )
    max_results: int = Field(default=5, ge=1, le=10, description="How many results to return.")
    topic: Literal["general", "news", "finance"] = Field(
        default="general", description="Use news for current events, finance for markets."
    )
    time_range: Literal["day", "week", "month", "year"] | None = Field(
        default=None, description="Only results published within this period."
    )


class SearchHit(BaseModel):
    title: str
    url: str
    snippet: str
    #: How to cite it in a reply, after the sentence's punctuation (spec §10.3).
    cite: str = ""


class SearchResults(BaseModel):
    query: str
    results: list[SearchHit]


class ReadParams(_Params):
    url: str = Field(min_length=1, max_length=2000, description="The http(s) address to read.")
    max_chars: int = Field(
        default=12_000,
        ge=500,
        le=1_000_000,
        description=(
            "Longest text to return; the rest is cut. A long result is kept whole by Enzo: you "
            "get its start and an id to read on."
        ),
    )


class Page(BaseModel):
    #: In full before a long page's shortened text: the addresses are what it can go on with.
    WHOLE_FIELDS: ClassVar[tuple[str, ...]] = ("url", "links")
    url: str  # after redirects
    title: str | None
    text: str
    truncated: bool
    #: Where it links to, those in its text first: "words address". A model that saw none guessed
    #: the next address, and a guess asks the user (ADR 0104).
    links: list[str] = Field(default_factory=list, exclude_if=operator.not_)
    #: How to cite it in a reply, after the sentence's punctuation (spec §10.3).
    cite: str = ""


def web_tools(
    *,
    tavily_key: KeyLookup,
    http: httpx2.AsyncClient,
    tavily_account: Callable[[], AccountSearch | None] = lambda: None,
    search_tool: Tool[Any, Any] | None = None,
    render: "Render | None" = None,
) -> list[Tool[Any, Any]]:
    """The web tools, bound to the user's Tavily sign-in or key (if any) and a shared HTTP
    client. ``search_tool``: Enzo's own search (ADR 0128), in Tavily's place. ``render``: opens a
    page that needs its scripts (ADR 0129)."""

    @tool(
        name="web_search",
        description=(
            "Search the web for current information: news, prices, facts, documentation. "
            "Returns titles, addresses and short snippets; cite the address of what you use. "
            "Read a result in full with read_page."
        ),
        timeout_s=30,
        untrusted_output=True,
        activity=_search_activity,
        # The query leaves the computer: private details in it ask first (§12.5, ADR 0029).
        summary=lambda p: f"Search the web for “{plain_words(p.query, 160)}”",
        outbound=lambda p: [Outgoing(p.query, "search")],
        reads=True,
    )
    async def web_search(params: SearchParams) -> SearchResults:
        account = tavily_account()
        if account is not None and (found := await account(params)) is not None:
            return found
        return await search(params, http=http, key=tavily_key())

    @tool(
        name="read_page",
        description=(
            "Read a web page or a PDF as plain text (no login, no clicks). Use it to read a "
            "search result, an address the user gave, or one of the `links` of a page you read: "
            "copy it, never guess one. A failure means only that this fetch failed."
        ),
        timeout_s=45,
        untrusted_output=True,
        activity=_read_activity,
        # The address goes to the site: one that carries a private detail asks first.
        summary=lambda p: f"Open {plain_words(p.url, 200)} to read it",
        outbound=lambda p: [Outgoing(address_words(p.url), "address")],
        address=lambda p: p.url,
        reads=True,
    )
    async def read_page(params: ReadParams) -> Page:
        return await fetch_page(params, http=http, render=render)

    return [search_tool or web_search, read_page]


def _search_activity(params: SearchParams) -> str:
    return f"Searching the web for “{plain_words(params.query, 60)}”"


def address_words(url: str) -> str:
    """What a web address tells the site beyond its name: its path and query, as words
    ("/collect?address=12+Oak+Street" is "collect address 12 Oak Street")."""
    parts = urlsplit(url)
    raw = " ".join((parts.path, parts.query, parts.fragment))
    return " ".join(re.sub(r"[/?&=#;_]+", " ", unquote_plus(raw)).split())


def _read_activity(params: ReadParams) -> str:
    return f"Reading {page_name(params.url)}"


def citation(url: str) -> str:
    """A source as a reply cites it (spec §10.3): its site and place as the link's words, its
    address as the link: ``[bbc.com/news/x](https://www.bbc.com/news/x)``. The apps show it as
    a citation and keep sentence punctuation before it."""
    label = page_name(url).replace("[", "(").replace("]", ")")
    return f"[{label}]({cited_url(url)})"


def cited_url(url: str) -> str:
    """``url`` as ``citation`` writes it: spaces and parentheses percent-encoded."""
    return url.replace(" ", "%20").replace("(", "%28").replace(")", "%29")


def page_name(url: str) -> str:
    """An address as people say it: ``https://www.bbc.com/news/`` is ``bbc.com/news``."""
    rest = url.split("://", 1)[-1].split("#", 1)[0].split("?", 1)[0]
    rest = rest.removeprefix("www.").rstrip("/")
    return plain_words(rest, 60) or url


async def search(
    params: SearchParams, *, http: httpx2.AsyncClient, key: str | None
) -> SearchResults:
    body: dict[str, object] = {
        "query": params.query,
        "max_results": params.max_results,
        "topic": params.topic,
        "search_depth": "basic",  # 1 credit; "advanced" costs 2 (docs.tavily.com, read 2026-11-18)
    }
    if params.time_range:
        body["time_range"] = params.time_range
    # A connected key takes precedence; keyless mode is free but rate-limited.
    headers = {"Authorization": f"Bearer {key}"} if key else {"X-Tavily-Access-Mode": "keyless"}
    try:
        response = await http.post(TAVILY_SEARCH, json=body, headers=headers)
    except httpx2.HTTPError as exc:
        msg = f"could not reach the search service ({type(exc).__name__})"
        raise WebToolError(msg) from exc
    if response.status_code == 401:
        msg = "the search service rejected the Tavily key: run /login tavily key with a new one"
        raise WebToolError(msg)
    if response.status_code in (429, 432, 433, 434):
        msg = "web search limit reached" + (
            "" if key else ": sign in to a free Tavily account with /login tavily for more searches"
        )
        raise WebToolError(msg)
    if response.status_code != 200:
        msg = f"the search service failed (HTTP {response.status_code})"
        raise WebToolError(msg)
    data = response.json()
    hits = [
        SearchHit(
            title=r.get("title") or r["url"],
            url=r["url"],
            snippet=r.get("content") or "",
            cite=citation(r["url"]),
        )
        for r in data.get("results", [])
        if isinstance(r, dict) and isinstance(r.get("url"), str)
    ]
    return SearchResults(query=params.query, results=hits)


async def fetch_page(
    params: ReadParams, *, http: httpx2.AsyncClient, render: "Render | None" = None
) -> Page:
    got = await fetch_body(params.url, http=http, limits=PAGE_LIMITS)
    if got.kind == PDF:
        return await _pdf_page(got.url, got.body, params.max_chars)
    page: Page | None = None
    problem: WebToolError | None = None
    try:
        page = await parsed(_to_page, got.url, got.kind, got.body, params.max_chars)
    except WebToolError as exc:  # no readable text: the scripts may write it
        problem = exc
    if render is not None and _needs_scripts(got, page) and (shown := await render(got)):
        opened = await parsed(_rendered_page, got.url, shown, params.max_chars)
        if opened is not None and len(opened.text) > len(page.text if page else ""):
            return opened
    if page is None:
        raise problem or WebToolError(f"{got.url} has no readable main text")
    return page


@dataclass(frozen=True, slots=True)
class Fetched:
    """A page as fetched: its address after redirects, its content type and its bytes."""

    url: str
    kind: str
    body: bytes


@dataclass(frozen=True, slots=True)
class Rendered:
    """A page after its scripts ran: its HTML, and the words a person would see."""

    html: str
    words: str


#: Opens a fetched page and runs its scripts; None when it could not.
type Render = Callable[[Fetched], Awaitable[Rendered | None]]


async def fetch_body(
    start: str,
    *,
    http: httpx2.AsyncClient,
    private_ok: Callable[[str], bool] | None = None,
    limits: Mapping[str, int] = TEXT_LIMITS,
) -> Fetched:
    """Fetch a text page, checking every redirect hop (SSRF guard).

    ``private_ok``: an address inside a private network that the user named themselves (a watch
    on a page on this computer, approved on its card) may be fetched. Every other hop is checked.
    """
    url = start
    for _ in range(MAX_REDIRECTS + 1):
        if private_ok is None or not private_ok(url):
            # Every hop: a redirect must not lead inside the network. The client made by
            # ``public_client`` checks again at connect time, so a name cannot change its answer.
            await check_public(url)
        request = http.build_request("GET", url, headers={"User-Agent": USER_AGENT})
        allowed = private_ok is not None and private_ok(url)
        host = urlsplit(url).hostname or ""
        try:
            with allow_private(host) if allowed else contextlib.nullcontext():
                response = await http.send(request, stream=True)
        except httpx2.HTTPError as exc:
            if REFUSED in str(exc):  # the name changed its answer after the check (M2)
                msg = f"{host} {REFUSED} when Enzo connected; Enzo does not read those"
                raise WebToolError(msg) from exc
            reason = type(exc).__name__
            msg = f"could not fetch {url} ({reason}); this fetch failed, the site may be fine"
            raise WebToolError(msg, unreached=True) from exc
        try:
            if response.is_redirect and "location" in response.headers:
                url = urljoin(url, response.headers["location"])
                continue
            if response.status_code != 200:
                msg = f"fetching {url} returned HTTP {response.status_code}; this fetch failed"
                raise WebToolError(msg, status=response.status_code)
            kind = response.headers.get("content-type", "").split(";")[0].strip().lower()
            if kind not in limits:
                msg = (
                    f"{url} is {kind or 'an unknown type'}, not a text page; it cannot be read here"
                )
                raise WebToolError(msg)
            body = await _read_capped(response, limits[kind])
        finally:
            await response.aclose()
        return Fetched(url, kind, body)
    msg = f"{start} redirected more than {MAX_REDIRECTS} times; this fetch failed"
    raise WebToolError(msg)


async def check_public(url: str) -> None:
    """Refuse non-web schemes and addresses inside private networks (SSRF guard).

    Without a proxy, the host is resolved here and every address must be public. When a proxy is
    configured for the host, the proxy resolves the name, so only literal IPs and names this
    machine can resolve are checked; ADR 0011 records that limit.
    """
    parts = urlsplit(url)
    if is_face_search_site(url):  # a hard boundary (ADR 0105)
        raise WebToolError(FACE_REFUSAL)
    if parts.scheme not in ("http", "https"):
        msg = f"only http and https pages can be read, not {parts.scheme or 'this address'}"
        raise WebToolError(msg)
    if not parts.hostname or parts.username or parts.password:
        msg = "that address has no host, or carries a login; it cannot be read"
        raise WebToolError(msg)
    host = parts.hostname
    private = await private_addresses(host, parts.port or (443 if parts.scheme == "https" else 80))
    if private is None:
        if _proxied(host):
            return  # the proxy resolves it (see docstring)
        msg = f"could not find the address of {host}; this fetch failed"
        raise WebToolError(msg, unreached=True)
    if private:
        where = ", ".join(private)
        msg = f"{host} points inside a private network ({where}); Enzo does not read those"
        raise WebToolError(msg)


async def private_addresses(host: str, port: int) -> list[str] | None:
    """The addresses of ``host`` inside a private network (loopback, LAN, link-local, cloud
    metadata), sorted; empty when all are public; None when the name does not resolve here."""
    literal = _ip(host.strip("[]"))
    addresses = {literal} if literal is not None else await _resolve(host, port)
    if addresses is None:
        return None
    return sorted(str(a) for a in addresses if not a.is_global)


type IP = ipaddress.IPv4Address | ipaddress.IPv6Address


def _ip(host: str) -> IP | None:
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        return None


async def _resolve(
    host: str, port: int
) -> set[ipaddress.IPv4Address | ipaddress.IPv6Address] | None:
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror:
        return None
    return {ipaddress.ip_address(info[4][0]) for info in infos}


def proxied(host: str) -> bool:
    """Whether requests to this host go through a proxy set in the environment (which then
    looks the name up, not this computer)."""
    return _proxied(host)


def _proxied(host: str) -> bool:
    proxies = urllib.request.getproxies()
    return bool(proxies.get("https") or proxies.get("http")) and not urllib.request.proxy_bypass(
        host
    )


async def _read_capped(response: httpx2.Response, limit: int) -> bytes:
    chunks: list[bytes] = []
    size = 0
    async for chunk in response.aiter_bytes():
        size += len(chunk)
        if size > limit:
            msg = f"{response.url} is larger than {limit // 1_000_000} MB; it was not read"
            raise WebToolError(msg)
        chunks.append(chunk)
    return b"".join(chunks)


def main_text(url: str, kind: str, body: bytes) -> tuple[str | None, str]:
    """A page's title and main text: as is for plain text, trafilatura's extraction for HTML."""
    if kind == "text/plain":
        return None, body.decode("utf-8", errors="replace")
    doc = trafilatura.bare_extraction(
        body, url=url, with_metadata=True, include_comments=False, include_tables=True
    )
    if doc is None or isinstance(doc, dict) or not doc.text:
        msg = f"{url} has no readable main text (it may need a browser to render)"
        raise WebToolError(msg)
    return doc.title, doc.text


#: The parts around a page's own text: their links come last.
_AROUND = frozenset({"nav", "header", "footer", "aside"})
#: Of a page's links, so many at most, in so many characters: enough to go on, few tokens.
MAX_LINKS = 40
MAX_LINKS_CHARS = 4_000
_LINK_WORDS = 60
#: Links looked at in a page made of them.
_LINKS_READ = 3_000


def page_links(url: str, body: bytes) -> list[str]:
    """Where a page links to, those in its own text first, in its order: "words address"."""
    tree = trafilatura.load_html(body)
    if tree is None:
        return []
    base = url
    with contextlib.suppress(ValueError):  # a broken one is no reason to lose the page
        base = next((urljoin(url, b.get("href", "")) for b in tree.iter("base")), url)
    here, own, around = without_hash(exact(url)), dict[str, str](), dict[str, str]()
    for a in islice(tree.iter("a"), _LINKS_READ):
        words = shorten(a.text_content(), _LINK_WORDS, placeholder="…")
        try:
            to = without_hash(urljoin(base, (a.get("href") or "").strip()))
            parts = urlsplit(to)
        except ValueError:
            continue
        if not words or parts.scheme not in ("http", "https") or not parts.hostname:
            continue
        if parts.username or re.search(r"\s", to) or exact(to) == here:
            continue
        beside = any(up.tag in _AROUND for up in a.iterancestors())
        (around if beside else own).setdefault(to, words)
    found, left = list[str](), MAX_LINKS_CHARS
    for to, words in (own | {k: v for k, v in around.items() if k not in own}).items():
        line = f"{words} {to}"
        if len(line) <= left and len(found) < MAX_LINKS:
            found.append(line)
            left -= len(line)
    return found


def _needs_scripts(got: Fetched, page: Page | None) -> bool:
    thin = page is None or len(page.text) < THIN_CHARS
    return thin and got.kind != "text/plain" and b"<script" in got.body.lower()


def _to_page(url: str, kind: str, body: bytes, max_chars: int) -> Page:
    title, text = main_text(url, kind, body)
    links = [] if kind == "text/plain" else page_links(url, body)
    return _page(url, title, text, max_chars, links)


def _rendered_page(url: str, shown: Rendered, max_chars: int) -> Page | None:
    """The main text of a page after its scripts ran, or all its words when little stands out."""
    title: str | None = None
    text = ""
    body = shown.html.encode()
    with contextlib.suppress(WebToolError):
        title, text = main_text(url, "text/html", body)
    words = shown.words.strip()
    if len(text) < THIN_CHARS and len(words) > len(text):
        text = words
    return _page(url, title, text, max_chars, page_links(url, body)) if text else None


async def _pdf_page(url: str, body: bytes, max_chars: int) -> Page:
    from enzo.documents.apart import pdf_apart  # noqa: PLC0415 - slow to import
    from enzo.documents.read import DocumentError  # noqa: PLC0415

    try:
        document = await pdf_apart(body, page_name(url), enough=max_chars)
    except DocumentError as exc:
        raise WebToolError(str(exc)) from exc
    return _page(url, document.title, document.text, max_chars)


def _page(
    url: str, title: str | None, text: str, max_chars: int, links: Sequence[str] = ()
) -> Page:
    return Page(
        url=url,
        title=title,
        text=text[:max_chars],
        truncated=len(text) > max_chars,
        links=list(links),
        cite=citation(url),
    )


def page_in(result: str) -> dict[str, object]:
    """The page a read gave back, from the result's own JSON: whole, or for a long one its address
    and its links, then its text. The page's text is a value in there, so it adds no address."""
    found: dict[str, object] = {}
    at = result.find("{")
    while at >= 0:
        try:
            part, end = json.JSONDecoder().raw_decode(result, at)
        except ValueError:  # its text was cut: nothing after it is read
            break
        if isinstance(part, dict):
            found = part | found
        at = result.find("{", end)
    return found
