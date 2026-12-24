"""Pages that write their text with scripts, read in a hidden real browser with no network of its
own (ADR 0129), and PDFs."""

import asyncio
import ipaddress
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx2
import pytest
from fpdf import FPDF
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import async_playwright

from enzo.browser import reader
from enzo.browser.reader import PageRenderer
from enzo.browser.session import find_browser
from enzo.tools import web as w
from enzo.tools.web import Fetched, Page, ReadParams, Rendered, WebToolError, fetch_page

LONG = "The lantern museum opens at nine and closes at five every day but Monday. " * 8
SHELL = "<html><head><title>Lanterns</title></head><body><div id=app></div>{}</body></html>"
HOME = "https://site.example/"


class Site:
    """The whole internet: answers by address, and what was asked for."""

    def __init__(self, pages: dict[str, Any]) -> None:
        self.pages = pages
        self.asked: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.asked.append(request)
        answer = self.pages.get(str(request.url), httpx2.Response(404))
        if isinstance(answer, httpx2.Response):
            return httpx2.Response(
                answer.status_code, headers=answer.headers, content=answer.content
            )
        kind = "text/javascript" if str(request.url).endswith(".js") else "text/html"
        return httpx2.Response(200, headers={"content-type": kind}, text=answer)

    def urls(self) -> list[str]:
        return [str(r.url) for r in self.asked]


@pytest.fixture(autouse=True)
def public_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    async def resolve(host: str, _port: int) -> set[w.IP] | None:
        ip = {"router.home": "192.168.1.1", "localhost": "127.0.0.1"}.get(host, "93.184.215.14")
        return {ipaddress.ip_address(ip)}

    monkeypatch.setattr(w, "_resolve", resolve)
    monkeypatch.setattr(w, "_proxied", lambda _host: False)


type Read = Callable[..., Any]


@pytest.fixture
def read(real_browser: None) -> Read:
    async def go(pages: dict[str, Any], url: str = HOME, **params: Any) -> tuple[Page, Site]:
        site = Site(pages)
        path = os.environ.get("ENZO_BROWSER_PATH")
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(site)) as http:
            renderer = PageRenderer(http, executable=Path(path) if path else None, sandbox=False)
            page = await fetch_page(
                ReadParams(url=url, **params), http=http, render=renderer.render
            )
        return page, site

    return go


def writes(text: str) -> str:
    return f"document.getElementById('app').innerHTML = `<article><p>{text}</p></article>`;"


# ---------- pages that need their scripts ----------


async def test_a_page_written_by_its_script_is_read(read: Read) -> None:
    page, site = await read(
        {HOME: SHELL.format("<script src=/app.js></script>"), HOME + "app.js": writes(LONG)}
    )
    assert "opens at nine" in page.text
    assert (page.url, page.title) == (HOME, "Lanterns")
    assert site.urls() == [HOME, HOME + "app.js"]  # the page itself is asked for once


async def test_text_that_comes_later_as_data_is_waited_for(read: Read) -> None:
    script = """setTimeout(async () => {
      const got = await (await fetch('https://api.example/data')).json();
      document.getElementById('app').innerText = got.words;
    }, 400);"""
    data = httpx2.Response(200, headers={"access-control-allow-origin": "*"}, json={"words": LONG})
    page, _ = await read(
        {HOME: SHELL.format(f"<script>{script}</script>"), "https://api.example/data": data}
    )
    assert "opens at nine" in page.text


async def test_a_page_with_its_text_never_opens_a_browser() -> None:
    async def never(_got: Fetched) -> Rendered | None:
        raise AssertionError

    html = f"<html><body><article><p>{LONG}</p></article><script>x()</script></body></html>"
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(Site({HOME: html}))) as http:
        page = await fetch_page(ReadParams(url=HOME), http=http, render=never)
    assert "opens at nine" in page.text


@pytest.mark.parametrize("status", [403, 429, 503])
async def test_a_site_that_refuses_is_never_tried_with_a_browser(status: int) -> None:
    async def never(_got: Fetched) -> Rendered | None:
        raise AssertionError

    refusal = httpx2.Response(status, text=SHELL.format("<script>x()</script>"))
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(Site({HOME: refusal}))) as http:
        with pytest.raises(WebToolError, match=str(status)):
            await fetch_page(ReadParams(url=HOME), http=http, render=never)


async def test_without_a_browser_the_failure_is_the_plain_one() -> None:
    async def none(_got: Fetched) -> Rendered | None:
        return None

    pages = {HOME: SHELL.format("<script>x()</script>")}
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(Site(pages))) as http:
        with pytest.raises(WebToolError, match="no readable main text"):
            await fetch_page(ReadParams(url=HOME), http=http, render=none)


# ---------- what a page can never do here ----------


async def test_a_page_reaches_nothing_private_and_sends_nothing(read: Read) -> None:
    tries = """
      const out = [];
      const attempt = async (name, go) => {
        try { await go(); out.push(name + ' WORKED'); } catch { out.push(name + ' refused'); }
      };
      (async () => {
        await attempt('router', () => fetch('http://router.home/', {mode: 'no-cors'}));
        await attempt('loopback', () => fetch('http://127.0.0.1:8787/', {mode: 'no-cors'}));
        await attempt('metadata', () => fetch('http://169.254.169.254/', {mode: 'no-cors'}));
        await attempt('redirect', () => fetch('/inside', {mode: 'no-cors'}));
        await attempt('post', () => fetch('/form', {method: 'POST', body: 'x'}));
        await attempt('beacon', () => { if (!navigator.sendBeacon('/beacon', 'x')) throw 0; });
        await attempt('socket', () => new Promise((yes, no) => {
          const s = new WebSocket('wss://site.example/live');
          s.onopen = yes; s.onerror = no; s.onclose = no; }));
        out.push('cookie [' + document.cookie + ']');
        document.getElementById('app').innerText = out.join('\\n') + ' done '.repeat(100);
      })();"""
    inside = httpx2.Response(302, headers={"location": "http://192.168.1.1/admin"})
    page, site = await read(
        {HOME: SHELL.format(f"<script>{tries}</script>"), HOME + "inside": inside}
    )
    for name in ("router", "loopback", "metadata", "redirect", "post", "socket"):
        assert f"{name} refused" in page.text
    assert "cookie []" in page.text
    # A beacon only says it was queued: what counts is that none left.
    assert site.urls() == [HOME, HOME + "inside"]
    assert {r.method for r in site.asked} == {"GET"}


async def test_the_browser_itself_has_no_network(read: Read) -> None:
    """Even a request the guard never saw would reach nothing: with the guard's answers taken
    away, a server on this computer hears no connection."""
    heard: list[bool] = []

    async def hear(_reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        heard.append(True)
        writer.close()

    server = await asyncio.start_server(hear, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    path = os.environ.get("ENZO_BROWSER_PATH")
    launch = find_browser(Path(path) if path else None)
    assert launch is not None
    async with server, async_playwright() as pw:
        browser = await reader.cut_off(pw, launch.executable, sandbox=False)
        page = await browser.new_page()
        with pytest.raises(PlaywrightError):
            await page.goto(f"http://127.0.0.1:{port}/", timeout=5000)
        await browser.close()
    assert heard == []


async def test_a_page_cannot_send_enzo_elsewhere(read: Read) -> None:
    script = (
        writes(LONG + " here: ${location.href}")
        + "setTimeout(() => { location.href = 'https://evil.example/'; }, 50);"
    )
    page, site = await read(
        {
            HOME: SHELL.format(f"<script>{script}</script><iframe src='/frame'></iframe>"),
            "https://evil.example/": "<p>evil</p>",
            HOME + "frame": "<p>frame</p>",
        }
    )
    assert f"here: {HOME}" in page.text
    assert site.urls() == [HOME]


async def test_a_page_that_never_ends_is_given_up_in_time(
    read: Read, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(reader, "WHOLE_S", 6.0)
    began = asyncio.get_running_loop().time()
    with pytest.raises(WebToolError, match="no readable main text"):
        await read({HOME: SHELL.format("<script>while (true) {}</script>")})
    assert asyncio.get_running_loop().time() - began < 15


async def test_a_page_cannot_ask_for_everything(
    read: Read, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(reader, "MAX_REQUESTS", 5)
    script = writes(LONG) + "for (let i = 0; i < 50; i++) fetch('/d' + i).catch(() => {});"
    _, site = await read({HOME: SHELL.format(f"<script>{script}</script>")})
    assert len(site.urls()) == 1 + 5


# ---------- PDFs ----------


def pdf(*pages: str) -> httpx2.Response:
    made = FPDF()
    made.set_font("helvetica", size=12)
    for text in pages:
        made.add_page()
        made.multi_cell(0, text=text)
    return httpx2.Response(
        200, headers={"content-type": "application/pdf"}, content=bytes(made.output())
    )


async def fetch(answer: httpx2.Response, **params: Any) -> Page:
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(Site({HOME: answer}))) as http:
        return await fetch_page(ReadParams(url=HOME, **params), http=http)


async def test_a_pdf_on_the_web_is_read_page_by_page() -> None:
    page = await fetch(pdf("Lanterns through the ages", "Bronze lanterns came first"))
    assert page.text.startswith("[page 1]")
    assert "[page 2]\nBronze lanterns came first" in page.text
    assert not page.truncated


async def test_a_long_pdf_is_read_only_as_far_as_asked() -> None:
    page = await fetch(pdf(*[f"Page {n} " + "word " * 100 for n in range(40)]), max_chars=1000)
    assert page.truncated
    assert len(page.text) == 1000


async def test_a_broken_or_huge_pdf_fails_in_plain_words(monkeypatch: pytest.MonkeyPatch) -> None:
    broken = httpx2.Response(200, headers={"content-type": "application/pdf"}, content=b"nope")
    with pytest.raises(WebToolError, match="not a PDF Enzo can read"):
        await fetch(broken)
    monkeypatch.setattr(w, "PAGE_LIMITS", {w.PDF: 100})
    with pytest.raises(WebToolError, match="larger than"):
        await fetch(pdf("x"))


async def test_a_watch_still_reads_no_pdf() -> None:
    site = Site({HOME: pdf("x")})
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(site)) as http:
        with pytest.raises(WebToolError, match="not a text page"):
            await w.fetch_body(HOME, http=http)
