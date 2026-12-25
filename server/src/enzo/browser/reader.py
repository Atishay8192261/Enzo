"""Reads a page that only shows its text once its scripts have run (ADR 0129).

``read_page`` fetches a page without running it. When what came back has scripts and next to no
text, the page is opened here, in a hidden browser made for this one read:

- **It cannot reach any network.** Chrome is given a proxy that does not exist, so every byte a
  page asks for is fetched by Enzo itself, with the client that refuses private addresses
  (``enzo.tools.pinned``) and checks every redirect. What Enzo does not answer does not load.
- **It is nobody.** A new, empty profile each time, thrown away after: no cookies, no sign-ins,
  never the browser a task drives (``enzo.browser.session``).
- **It is sandboxed, or not opened**: never as root on Linux, where Chrome has no sandbox.
- **It only looks.** Scripts and the data they ask for by GET load; nothing is sent, clicked,
  downloaded or opened, and the page cannot go to another address.

It is read_page with scripts, not a browser task: nothing here can act for the user, so it asks for
no approval, as read_page asks for none.
"""

import asyncio
import contextlib
import logging
import os
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin

import httpx2
from playwright.async_api import (
    Browser,
    Page,
    Playwright,
    ProxySettings,
    Route,
    WebSocketRoute,
    async_playwright,
)
from playwright.async_api import Error as PlaywrightError

from enzo.browser.session import find_browser
from enzo.tools.web import MAX_REDIRECTS, USER_AGENT, Fetched, Rendered, WebToolError, check_public

log = logging.getLogger("enzo.browser.reader")

#: Start to end, the browser's own start included.
WHOLE_S = 15.0
#: The text is taken once it stopped growing for this long with nothing still loading.
QUIET_S = 0.6
LOOK_S = 0.2
MAX_REQUESTS = 150
MAX_BYTES = 15_000_000
MAX_HTML_CHARS = 3_000_000
MAX_WORDS_CHARS = 1_000_000
#: What a page needs to write its text. Pictures, styles, fonts and frames do not load.
WANTED = frozenset({"script", "xhr", "fetch"})
#: Headers of an answer the browser needs to read it; the rest (cookies above all) stay out.
KEPT_HEADERS = ("content-type", "access-control-allow-origin", "access-control-allow-credentials")
#: No way out but through Enzo: a proxy nobody listens on, for this computer's own addresses too.
NOWHERE: ProxySettings = {"server": "socks5://127.0.0.1:1", "bypass": "<-loopback>"}
SIZE_JS = "() => document.body ? document.body.innerText.length : 0"
TAKE_JS = """([html, words]) => [
  document.documentElement.outerHTML.slice(0, html),
  document.body ? document.body.innerText.slice(0, words) : "",
]"""


@dataclass
class _Visit:
    """One page being read: what it may still load, and what is loading now."""

    start: Fetched
    http: httpx2.AsyncClient
    opened: bool = False
    requests: int = 0
    bytes: int = 0
    loading: int = 0

    async def guard(self, route: Route) -> None:
        """Every request of the page. One that fails or is not wanted does not load."""
        self.loading += 1
        try:
            if not await self._answer(route):
                await route.abort("aborted")  # a page that tried to leave stays as it was
        except PlaywrightError:
            pass  # the page is gone
        except (WebToolError, httpx2.HTTPError, ValueError):
            with contextlib.suppress(PlaywrightError):
                await route.abort()
        finally:
            self.loading -= 1

    async def _answer(self, route: Route) -> bool:
        request = route.request
        if request.is_navigation_request():
            if self.opened or request.url.split("#")[0] != self.start.url.split("#")[0]:
                return False  # the page wants to go elsewhere, or to open a frame or a window
            self.opened = True
            await route.fulfill(
                status=200, headers={"content-type": self.start.kind}, body=self.start.body
            )
            return True
        if request.method != "GET" or request.resource_type not in WANTED:
            return False
        self.requests += 1
        if self.requests > MAX_REQUESTS:
            return False
        sent = await request.all_headers()
        headers: dict[str, str] = {k: sent[k] for k in ("accept", "origin", "referer") if k in sent}
        async with self._get(request.url, headers) as answer:
            body = b""
            async for chunk in answer.aiter_bytes():
                body += chunk
                self.bytes += len(chunk)
                if self.bytes > MAX_BYTES:
                    return False
            kept = {k: v for k in KEPT_HEADERS if (v := answer.headers.get(k))}
            await route.fulfill(status=answer.status_code, headers=kept, body=body)
        return True

    @contextlib.asynccontextmanager
    async def _get(self, url: str, headers: dict[str, str]) -> AsyncIterator[httpx2.Response]:
        """The answer at the end of ``url``'s redirects, every hop checked as read_page does."""
        for _ in range(MAX_REDIRECTS + 1):
            await check_public(url)
            request = self.http.build_request(
                "GET", url, headers={**headers, "User-Agent": USER_AGENT}
            )
            answer = await self.http.send(request, stream=True)
            try:
                if not (answer.is_redirect and "location" in answer.headers):
                    yield answer
                    return
                url = urljoin(url, answer.headers["location"])
            finally:
                await answer.aclose()
        msg = f"{url} redirected more than {MAX_REDIRECTS} times"
        raise WebToolError(msg)


class PageRenderer:
    """Opens one page at a time (``read_page``'s ``render``)."""

    def __init__(
        self,
        http: httpx2.AsyncClient,
        *,
        executable: Path | None = None,
        sandbox: bool | None = None,
    ) -> None:
        self._http = http
        self._executable = executable
        #: Linux cannot sandbox a browser run as root. Nobody is asked before this read, so there
        #: no page is opened at all. ``sandbox`` False: a test, with its own pages.
        self._blocked = sandbox is None and os.geteuid() == 0
        self._sandbox = sandbox is not False
        self._turn = asyncio.Lock()

    async def render(self, got: Fetched) -> Rendered | None:
        """The page after its scripts ran; None when no browser could show it."""
        launch = None if self._blocked else find_browser(self._executable)
        if launch is None:
            return None
        visit = _Visit(got, self._http)
        async with self._turn:
            try:
                async with asyncio.timeout(WHOLE_S), async_playwright() as pw:
                    browser = await cut_off(pw, launch.executable, sandbox=self._sandbox)
                    try:
                        return await _read(browser, visit)
                    finally:
                        with contextlib.suppress(PlaywrightError):
                            await browser.close()
            except (PlaywrightError, TimeoutError, OSError) as exc:
                log.warning("reader.failed", extra={"why": type(exc).__name__})
                return None


async def cut_off(pw: Playwright, executable: Path | None, *, sandbox: bool) -> Browser:
    """A hidden browser that can reach nothing by itself."""
    return await pw.chromium.launch(
        executable_path=executable,
        headless=True,
        chromium_sandbox=sandbox,
        proxy=NOWHERE,
        args=["--force-webrtc-ip-handling-policy=disable_non_proxied_udp"],
    )


async def _read(browser: Browser, visit: _Visit) -> Rendered:
    context = await browser.new_context(
        user_agent=USER_AGENT,
        accept_downloads=False,
        # A service worker would answer requests the guard never sees.
        service_workers="block",
    )
    await context.route("**/*", visit.guard)
    await context.route_web_socket("**/*", _no_socket)
    page = await context.new_page()
    await page.goto(visit.start.url, wait_until="domcontentloaded")
    await _quiet(page, visit)
    html, words = await page.evaluate(TAKE_JS, [MAX_HTML_CHARS, MAX_WORDS_CHARS])
    return Rendered(html=str(html), words=str(words))


async def _quiet(page: Page, visit: _Visit) -> None:
    """Until the page's text stopped growing with nothing still loading. A page that never
    settles is taken as it is, in time for the whole read to finish."""
    clock = asyncio.get_running_loop().time
    until = clock() + WHOLE_S / 2
    size, since = -1, clock()
    while clock() < until:
        now = await page.evaluate(SIZE_JS)
        if now != size or visit.loading:
            size, since = now, clock()
        elif clock() - since >= QUIET_S:
            return
        await asyncio.sleep(LOOK_S)


async def _no_socket(socket: WebSocketRoute) -> None:
    with contextlib.suppress(PlaywrightError):
        await socket.close()
