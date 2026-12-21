"""Every gateway response tells the browser to keep the web app to Enzo's own origin: no frames
on other sites, no scripts or requests to other sites. A route's own stricter policy is kept."""

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route
from starlette.testclient import TestClient

from enzo.gateway.headers import POLICY, SecurityHeaders
from enzo.store.repository import Store
from tests.gateway.test_api import client, service

EVIL = {"Origin": "https://evil.example"}


async def test_every_response_keeps_the_web_app_to_its_own_origin(store: Store) -> None:
    async with client(service(store, {})) as c:
        r = await c.get("/conversations")
    assert r.status_code == 200
    policy = r.headers["content-security-policy"]
    assert policy == POLICY
    for part in (
        "frame-ancestors 'none'",
        "script-src 'self'",
        "connect-src 'self'",
        "object-src 'none'",
        "base-uri 'none'",
    ):
        assert part in policy
    assert "unsafe-eval" not in policy
    assert "script-src 'self' 'unsafe-inline'" not in policy
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["referrer-policy"] == "same-origin"


async def test_a_refusal_and_a_missing_page_carry_the_headers_too(store: Store) -> None:
    async with client(service(store, {})) as c:
        refused = await c.post("/conversations", json={"kind": "main"}, headers=EVIL)
        missing = await c.get("/no-such-route")
    assert refused.status_code == 403
    assert missing.status_code == 404
    for r in (refused, missing):
        assert r.headers["content-security-policy"] == POLICY
        assert r.headers["x-frame-options"] == "DENY"


def test_a_route_keeps_its_own_policy() -> None:
    def own(_request: Request) -> Response:
        return Response("x", headers={"Content-Security-Policy": "sandbox"})

    app = Starlette(routes=[Route("/own", own)])
    app.add_middleware(SecurityHeaders)
    r = TestClient(app).get("/own")
    # A route's own policy wins and is not joined by a second, looser one.
    assert r.headers.get_list("content-security-policy") == ["sandbox"]
    assert r.headers.get_list("x-frame-options") == ["DENY"]
