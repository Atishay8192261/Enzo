"""Sign-in pages answer only the user's own programs (security review M11)."""

import os
import socket
import sys
from pathlib import Path

import httpx2
import pytest
from fastapi import FastAPI

from enzo.config import Settings
from enzo.gateway.app import StripApiPrefix, create_app
from enzo.gateway.same_user import REFUSED, SameUserSignIns, socket_owner

ME = 1000
OTHER = 1001


def _app(owner: int | None, linux: bool = True) -> FastAPI:
    app = FastAPI()

    @app.get("/auth/web")
    def web() -> str:
        return "signed in"

    @app.get("/auth/google/callback")
    def callback() -> str:
        return "connected"

    @app.get("/brains")
    def brains() -> str:
        return "brains"

    app.add_middleware(SameUserSignIns, owner=lambda _l, _r: owner, me=ME, linux=linux)
    return app


def _client(app: FastAPI, host: str = "127.0.0.1") -> httpx2.AsyncClient:
    transport = httpx2.ASGITransport(app=app, client=(host, 50123))
    return httpx2.AsyncClient(transport=transport, base_url="http://127.0.0.1:8787")


@pytest.mark.parametrize("path", ["/auth/web?code=copied", "/auth/google/callback?state=s"])
async def test_another_users_browser_cannot_use_a_sign_in_link(path: str) -> None:
    async with _client(_app(OTHER)) as c:
        answer = await c.get(path)
    assert answer.status_code == 403
    assert answer.text == REFUSED


@pytest.mark.parametrize("owner", [ME, 0, None])
async def test_the_users_own_browser_root_or_an_unknown_socket_signs_in(owner: int | None) -> None:
    async with _client(_app(owner)) as c:
        assert (await c.get("/auth/web")).text == '"signed in"'


async def test_other_routes_other_computers_and_other_systems_are_unchanged() -> None:
    async with _client(_app(OTHER)) as c:
        assert (await c.get("/brains")).status_code == 200
    async with _client(_app(OTHER), host="100.64.0.7") as c:
        assert (await c.get("/auth/web")).status_code == 200
    async with _client(_app(OTHER, linux=False)) as c:
        assert (await c.get("/auth/web")).status_code == 200


async def test_the_gateway_checks_sign_in_links_under_the_web_apps_prefix_too() -> None:
    app = create_app(Settings(env="test"))
    order: list[object] = [m.cls for m in app.user_middleware]  # outermost first
    # The prefix is stripped first, so /api/auth/… is checked like /auth/….
    assert order.index(StripApiPrefix) < order.index(SameUserSignIns)


def test_the_owner_is_read_from_the_kernels_table(tmp_path: Path) -> None:
    header = "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid\n"
    # 127.0.0.1:50123 -> 127.0.0.1:8787, owned by uid 1001; then the gateway's own end.
    (tmp_path / "tcp").write_text(
        header
        + "   0: 0100007F:C3CB 0100007F:2253 01 00000000:00000000 00:00000000 00000000  1001 0 1\n"
        + "   1: 0100007F:2253 0100007F:C3CB 01 00000000:00000000 00:00000000 00000000  1000 0 2\n"
        + "   2: garbage\n",
        encoding="ascii",
    )
    # A dual-stack socket: ::ffff:127.0.0.1:50124 -> ::ffff:127.0.0.1:8787, uid 1002.
    mapped = "0000000000000000FFFF00000100007F"
    (tmp_path / "tcp6").write_text(
        header + f"   0: {mapped}:C3CC {mapped}:2253 01 0:0 00:0 0  1002 0 3\n", encoding="ascii"
    )
    assert socket_owner(("127.0.0.1", 50123), ("127.0.0.1", 8787), tmp_path) == OTHER
    assert socket_owner(("127.0.0.1", 8787), ("127.0.0.1", 50123), tmp_path) == ME
    assert socket_owner(("::ffff:127.0.0.1", 50124), ("127.0.0.1", 8787), tmp_path) == 1002
    assert socket_owner(("127.0.0.1", 1), ("127.0.0.1", 8787), tmp_path) is None
    assert socket_owner(("not an address", 1), ("127.0.0.1", 8787), tmp_path) is None
    assert socket_owner(("127.0.0.1", 1), ("127.0.0.1", 8787), tmp_path / "missing") is None


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="/proc/net is Linux's")
def test_a_real_connection_is_owned_by_this_user() -> None:
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        with socket.create_connection(server.getsockname()) as browser:
            accepted, _ = server.accept()
            with accepted:
                assert socket_owner(browser.getsockname(), server.getsockname()) == os.getuid()
