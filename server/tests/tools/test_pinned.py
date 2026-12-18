"""DNS rebinding (finding M2): a name that is public when checked and private when connected."""

import ipaddress
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar

import httpx2
import pytest

from enzo.tools import pinned, web
from enzo.tools.pinned import PinnedTransport, public_client
from enzo.tools.web import WebToolError, fetch_body

PUBLIC = ipaddress.ip_address("93.184.216.34")
LOOPBACK = ipaddress.ip_address("127.0.0.1")


class Page(BaseHTTPRequestHandler):
    hits: ClassVar[list[str]] = []

    def do_GET(self) -> None:
        Page.hits.append(self.headers.get("Host", ""))
        body = b"the router's admin page"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args: object) -> None:
        pass


@pytest.fixture
def port() -> Iterator[int]:
    """A page on this computer, standing in for a router, a tailnet or cloud metadata."""
    Page.hits = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1]
    server.shutdown()
    server.server_close()


@pytest.fixture
def rebinding(monkeypatch: pytest.MonkeyPatch) -> None:
    """rebind.test answers a public address to the check and loopback to the connect."""

    async def check(host: str, port: int) -> set[web.IP]:
        return {PUBLIC}

    async def connect(host: str, port: int) -> list[pinned.IP]:
        return [LOOPBACK]

    monkeypatch.setattr(web, "_resolve", check)
    monkeypatch.setattr(pinned, "addresses", connect)


def client() -> httpx2.AsyncClient:
    return httpx2.AsyncClient(transport=PinnedTransport(), follow_redirects=False)


@pytest.mark.usefixtures("rebinding")
async def test_a_name_that_turns_private_after_the_check_is_not_read(port: int) -> None:
    async with client() as http:
        with pytest.raises(WebToolError, match="points inside a private network when Enzo"):
            await fetch_body(f"http://rebind.test:{port}/", http=http)
    assert Page.hits == []  # nothing reached the page


@pytest.mark.usefixtures("rebinding")
async def test_a_private_page_the_user_approved_is_read_at_the_checked_address(
    port: int,
) -> None:
    """A watch on a page on this computer: the name is not one this system knows, so the page
    is reached only because the connect uses the address that was checked."""
    async with client() as http:
        got = await fetch_body(f"http://rebind.test:{port}/", http=http, private_ok=lambda _u: True)
    assert got.body == b"the router's admin page"
    assert Page.hits == [f"rebind.test:{port}"]  # the request still names the host


async def test_a_literal_private_address_is_refused_at_connect(port: int) -> None:
    async with client() as http:
        with pytest.raises(httpx2.ConnectError, match="private network"):
            await http.get(f"http://127.0.0.1:{port}/")
    assert Page.hits == []


async def test_reads_go_through_the_proxy_when_one_is_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example:3128")
    async with public_client() as http:
        assert not any(isinstance(t, PinnedTransport) for t in http._mounts.values())
    for name in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY"):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)
    async with public_client() as http:
        assert isinstance(http._transport, PinnedTransport)
