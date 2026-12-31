"""Web tools against a fake network: the request on the wire, the SSRF guard, honest failures."""

import asyncio
import ipaddress
import time
from collections.abc import Callable
from typing import Any

import httpx2
import pytest
import trafilatura

from enzo.brain import ToolCall
from enzo.search import OwnSearch, own_search_tool
from enzo.tools import ToolRegistry
from enzo.tools import web as w
from enzo.tools.web import ReadParams, WebToolError, check_public, fetch_page

type Handler = Callable[[httpx2.Request], httpx2.Response]

ARTICLE = """<html><head><title>Rain in Paris</title></head><body>
<nav>Home | News | Weather</nav>
<article><h1>Rain in Paris</h1>
<p>Heavy rain is expected in Paris on Tuesday, with up to forty millimetres falling by evening.</p>
<p>Officials advise travellers to check train times before leaving, as some lines may close.</p>
</article><footer>Copyright</footer></body></html>"""


def client(handler: Handler) -> httpx2.AsyncClient:
    return httpx2.AsyncClient(transport=httpx2.MockTransport(handler), follow_redirects=False)


@pytest.fixture(autouse=True)
def public_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    """Names resolve to a public address unless a test says otherwise (no real DNS in tests)."""

    async def resolve(host: str, _port: int) -> set[w.IP] | None:
        table = {"localhost": "127.0.0.1", "router.home": "192.168.1.1", "nowhere.test": None}
        ip = table.get(host, "93.184.215.14")
        return None if ip is None else {ipaddress.ip_address(ip)}

    monkeypatch.setattr(w, "_resolve", resolve)
    monkeypatch.setattr(w, "_proxied", lambda _host: False)


# ---------- web_search ----------


class Recorder:
    def __init__(self, status: int = 200, body: object | None = None) -> None:
        self.status = status
        self.body = body if body is not None else {"query": "q", "results": []}
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return httpx2.Response(self.status, json=self.body)


# ---------- check_public (SSRF guard) ----------


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/admin",
        "http://localhost:8787/connections",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/",
        "http://[::1]/",
        "http://[fd00::1]/",
        "http://router.home/",
        "http://0.0.0.0/",
    ],
)
async def test_private_and_internal_addresses_are_refused(url: str) -> None:
    with pytest.raises(WebToolError, match="private network"):
        await check_public(url)


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("file:///etc/passwd", "only http and https"),
        ("ftp://example.com/x", "only http and https"),
        ("javascript:alert(1)", "only http and https"),
        ("https://user:pass@example.com/", "carries a login"),
        ("https:///no-host", "has no host"),
        ("https://nowhere.test/", "could not find the address"),
    ],
)
async def test_other_bad_addresses_are_refused(url: str, message: str) -> None:
    with pytest.raises(WebToolError, match=message):
        await check_public(url)


async def test_public_addresses_pass(monkeypatch: pytest.MonkeyPatch) -> None:
    await check_public("https://example.com/page")
    await check_public("http://8.8.8.8/")
    # Behind a proxy that resolves names itself, an unresolvable name goes to the proxy.
    monkeypatch.setattr(w, "_proxied", lambda _host: True)
    await check_public("https://nowhere.test/")
    with pytest.raises(WebToolError, match="private network"):
        await check_public("http://127.0.0.1/")  # literal IPs are still checked


# ---------- read_page ----------


def page(body: str | bytes, kind: str = "text/html; charset=utf-8", status: int = 200) -> Handler:
    data = body.encode() if isinstance(body, str) else body
    return lambda _r: httpx2.Response(status, content=data, headers={"content-type": kind})


async def read(handler: Handler, url: str = "https://example.com/a", **kw: int) -> w.Page:
    async with client(handler) as http:
        return await fetch_page(ReadParams(url=url, **kw), http=http)


async def test_reads_the_main_text_of_a_page() -> None:
    got = await read(page(ARTICLE))
    assert got.title == "Rain in Paris"
    assert "forty millimetres" in got.text
    assert "Copyright" not in got.text  # boilerplate dropped
    assert (got.url, got.truncated) == ("https://example.com/a", False)


async def test_plain_text_and_truncation() -> None:
    got = await read(page("x" * 2000, "text/plain"), max_chars=500)
    assert (len(got.text), got.truncated, got.title) == (500, True, None)


async def test_follows_public_redirects_and_reports_the_final_address() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/old":
            return httpx2.Response(301, headers={"location": "/new"})
        return page(ARTICLE)(request)

    got = await read(handler, "https://example.com/old")
    assert got.url == "https://example.com/new"


async def test_a_redirect_into_the_private_network_is_refused() -> None:
    seen: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(str(request.url))
        return httpx2.Response(302, headers={"location": "http://169.254.169.254/latest/"})

    with pytest.raises(WebToolError, match="private network"):
        await read(handler)
    assert seen == ["https://example.com/a"]  # the private address was never requested


async def test_redirect_loops_stop() -> None:
    loop = lambda _r: httpx2.Response(302, headers={"location": "/a"})  # noqa: E731
    with pytest.raises(WebToolError, match="redirected more than 5 times"):
        await read(loop)


@pytest.mark.parametrize(
    ("handler", "message"),
    [
        (page(b"%PDF-1.7", "application/pdf"), "application/pdf, not a text page"),
        (page("gone", status=404), "returned HTTP 404; this fetch failed"),
        # a JavaScript app shell: nothing to read without a browser
        (
            page('<html><body><div id="root"></div><script>app()</script></body></html>'),
            "no readable main text",
        ),
    ],
)
async def test_unreadable_pages_fail_honestly(handler: Handler, message: str) -> None:
    with pytest.raises(WebToolError, match=message) as exc:
        await read(handler)
    assert "down" not in str(exc.value)  # §7.2.4: a failed fetch is not "the site is down"


async def test_huge_pages_are_not_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(w, "MAX_PAGE_BYTES", 1000)
    with pytest.raises(WebToolError, match="larger than"):
        await read(page("x" * 5000, "text/plain"))


async def test_unreachable_page_says_only_the_fetch_failed() -> None:
    def down(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("refused", request=request)

    with pytest.raises(WebToolError, match="this fetch failed, the site may be fine"):
        await read(down)


async def test_web_tools_through_the_registry_are_fenced() -> None:
    async with client(page(ARTICLE)) as http:
        registry = ToolRegistry(w.web_tools(search=own_search_tool(OwnSearch(http)), http=http))
        call = ToolCall(id="c1", name="read_page", arguments_json='{"url": "https://example.com"}')
        outcome = await registry.execute(call)
    assert outcome.status == "ok"
    assert outcome.result.content.startswith('<untrusted-data source="read_page" id="')
    assert "forty millimetres" in outcome.result.content


async def _loop_answers_while(work: Callable[[], object]) -> int:
    """How often the event loop ran other work while ``work()`` was awaited."""
    ticks = 0
    done = False

    async def tick() -> None:
        nonlocal ticks
        while not done:
            await asyncio.sleep(0.01)
            ticks += 1

    ticker = asyncio.create_task(tick())
    await asyncio.sleep(0)
    try:
        await work()  # type: ignore[misc]
    finally:
        done = True
        await ticker
    return ticks


async def test_a_page_is_parsed_off_the_event_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    """A big page takes seconds to parse; the gateway keeps answering meanwhile (M15)."""
    real = trafilatura.bare_extraction

    def slow(*args: Any, **kwargs: Any) -> Any:
        time.sleep(0.3)  # what a 3 MB page costs, shortened
        return real(*args, **kwargs)

    monkeypatch.setattr(trafilatura, "bare_extraction", slow)
    pages: list[w.Page] = []

    async def reading() -> None:
        pages.append(await read(page(ARTICLE)))

    assert await _loop_answers_while(reading) >= 10
    assert pages[0].title == "Rain in Paris"
