"""Try the sign-in of every popular connector, and of Tavily, as far as it goes without an account.

For each address in clients/chat/src/popular.json (hidden ones too), and Tavily's, or those given
as arguments, this runs Enzo's own sign-in code (enzo.connectors.sign_in): find the server's
sign-in service, register Enzo with it, and get its sign-in page. Then it opens that page once,
without following it into a browser, to see that the service accepts the client and the address it
returns to. Nobody signs in, nothing is saved and no browser opens. Registering leaves an unused
"Enzo" client at the service, as any first sign-in does.

    uv run --project server python scripts/check_sign_ins.py [name=url ...]

``ok``: the service sent the browser on to sign in, or showed a page that asks to. ``FAIL``: it
refused, also when its error page comes with HTTP 200. ``?``: the page could not be told apart, so
open it by hand. Exit code 0 only when every one is ``ok``.

Each run leaves one more unused client at every service, so don't run it on a schedule. The first
real run was 2026-12-22: all eight took Enzo.
"""

import asyncio
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx2

from enzo.connectors.custom import CustomError, ServerSpec, client_factory, server_of
from enzo.connectors.mcp import McpConnector
from enzo.connectors.sign_in import CALLBACK_PATH, SignIns
from enzo.connectors.tavily import MCP_URL as TAVILY

POPULAR = Path(__file__).parent.parent / "clients" / "chat" / "src" / "popular.json"
CALLBACK = f"http://127.0.0.1:8787{CALLBACK_PATH}"


async def try_one(name: str, url: str) -> tuple[bool | None, str]:
    spec = ServerSpec(name=name, url=url, sign_in=True)
    sign_ins = SignIns(CALLBACK)
    try:
        attempt = await sign_ins.start(
            spec, lambda auth: McpConnector(server_of(spec), client_factory(spec, None, auth=auth))
        )
        return await page(attempt.url or "")
    except CustomError as exc:
        return False, str(exc)
    finally:
        await sign_ins.close()


async def page(
    url: str, transport: httpx2.AsyncBaseTransport | None = None
) -> tuple[bool | None, str]:
    """What the sign-in page answers (``transport``: a fake service, for tests)."""
    host = urlsplit(url).hostname
    async with httpx2.AsyncClient(timeout=20, transport=transport) as http:
        try:
            answer = await http.get(url)
        except httpx2.HTTPError as exc:
            return False, f"{host}: the sign-in page did not answer ({type(exc).__name__})"
    good, seen = judge(answer)
    if good is False:
        return False, f"{host}: the sign-in page refused Enzo ({seen})"
    return good, f"registered; {host} answered HTTP {answer.status_code}{seen}"


#: In a page's title or main heading: it is an error, whatever its HTTP status.
_WRONG = re.compile(
    r"\b(error|invalid|not found|denied|forbidden|unauthori[sz]ed|expired|went wrong|"
    r"unavailable|not supported|unable|failed|oops)\b",
    re.IGNORECASE,
)
#: In what a page shows: it asks a person to sign in or to allow Enzo.
_ASKS = re.compile(
    r"\b(sign in|signin|log in|login|continue with|authori[sz]e|approve|allow|grant|"
    r"wants? (?:to )?access|requesting access)\b",
    re.IGNORECASE,
)


def judge(answer: httpx2.Response) -> tuple[bool | None, str]:
    """Whether a sign-in page took Enzo (None: it can't be told), and what was seen. A refusal is
    a 4xx, a redirect with an OAuth ``error``, or an error page with HTTP 200, which its title
    and heading give away. A 200 counts only when the page asks someone to sign in or allow."""
    to = answer.headers.get("location", "")
    error = parse_qs(urlsplit(to).query).get("error")
    if error or answer.status_code >= httpx2.codes.BAD_REQUEST:
        return False, _short(error[0]) if error else f"HTTP {answer.status_code}"
    if answer.is_redirect:
        return True, ""
    if "json" in answer.headers.get("content-type", ""):
        return False, "JSON instead of a page"
    shown = _Shown()
    shown.feed(answer.text)
    title = _short(" ".join(shown.title)) or "no title"
    if _WRONG.search(" ".join([*shown.title, *shown.heading])):
        return False, f"HTTP {answer.status_code}, but an error page: “{title}”"
    if _ASKS.search(" ".join([*shown.title, *shown.words])):
        return True, f", a page that asks to sign in or allow: “{title}”"
    return None, f", but the page does not say what it is: “{title}”. Open it by hand"


class _Shown(HTMLParser):
    """A page's title, its first headings and the words it shows (never its scripts)."""

    def __init__(self) -> None:
        super().__init__()
        self.title: list[str] = []
        self.heading: list[str] = []
        self.words: list[str] = []
        self._in: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("title", "h1", "h2", "script", "style"):
            self._in.append(tag)
        if tag == "input":  # a button's words may be its value
            self.words += [
                v for k, v in attrs if k == "value" and v and dict(attrs).get("type") == "submit"
            ]

    def handle_endtag(self, tag: str) -> None:
        if tag in self._in:
            self._in.remove(tag)

    def handle_data(self, data: str) -> None:
        if "script" in self._in or "style" in self._in:
            return
        if "title" in self._in:
            self.title.append(data)
        elif self._in:
            self.heading.append(data)
        self.words.append(data)


def _short(text: str) -> str:
    """A service's own words, safe to print: one line, printable, at most 80 characters."""
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())[:80]


async def main(args: list[str]) -> int:
    if args:
        servers = [tuple(a.split("=", 1)) for a in args]
    else:
        servers = [(p["name"], p["url"]) for p in json.loads(POPULAR.read_text(encoding="utf-8"))]
        servers.append(("tavily", TAVILY))
    good = True
    for name, url in servers:
        ok, said = await try_one(name, url)
        good = good and ok is True
        mark = {True: "ok  ", False: "FAIL", None: "?   "}[ok]
        print(f"{mark} {name:<12} {url}  {said}", flush=True)
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
