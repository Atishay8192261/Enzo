"""The hosted demo's front door (ADR 0103): an invite reaches its own Enzo, nothing else does."""

from collections.abc import AsyncIterator
from pathlib import Path

import httpx2
import pytest

from enzo.demo import invites
from enzo.demo.door import COOKIE, Visitors, door

Sent = list[httpx2.Request]


class Streamed(httpx2.AsyncByteStream):
    """A body sent as it comes, like an Enzo's (a canned one counts as read already)."""

    def __init__(self, chunks: list[bytes]) -> None:
        self._chunks = chunks

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for chunk in self._chunks:
            yield chunk


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> Sent:
    """What reached a visitor's Enzo; every Enzo answers at once."""

    async def ready(_self: Visitors, _invite: invites.Invite) -> bool:
        return True

    monkeypatch.setattr(Visitors, "ready", ready)
    return []


@pytest.fixture
async def front(tmp_path: Path, sent: Sent) -> AsyncIterator[httpx2.AsyncClient]:
    def enzo(request: httpx2.Request) -> httpx2.Response:
        sent.append(request)
        headers = [("set-cookie", "a=1"), ("set-cookie", "b=2")]
        return httpx2.Response(200, headers=headers, stream=Streamed([b"{}"]))

    behind = httpx2.AsyncClient(transport=httpx2.MockTransport(enzo))
    app = door(tmp_path, here={}, http=behind)
    async with app.router.lifespan_context(app):
        yield httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url="https://demo.example"
        )


async def test_without_an_invite_no_enzo_is_reached(
    tmp_path: Path, front: httpx2.AsyncClient, sent: Sent
) -> None:
    invites.create(tmp_path, "ada")
    assert (await front.get("/")).status_code == 403
    assert (
        await front.get("/api/brains", headers={"cookie": f"{COOKIE}=guess"})
    ).status_code == 403
    assert (await front.get("/i/guess")).status_code == 404
    assert sent == []


async def test_an_invite_link_opens_that_visitors_own_enzo(
    tmp_path: Path, front: httpx2.AsyncClient, sent: Sent
) -> None:
    ada = invites.create(tmp_path, "ada")
    invites.create(tmp_path, "grace")
    opened = await front.get(f"/i/{ada.token}")
    assert opened.status_code == 303
    assert opened.headers["location"] == "/"
    cookie = opened.headers["set-cookie"]
    assert cookie.startswith(f"{COOKIE}={ada.token};")
    assert "HttpOnly" in cookie
    assert "Secure" in cookie
    answer = await front.get(
        "/api/brains?x=1%202", headers={"cookie": f"{COOKIE}={ada.token}; other=kept-out"}
    )
    assert answer.status_code == 200
    assert answer.headers.get_list("set-cookie") == ["a=1", "b=2"]
    (request,) = sent
    assert request.url.host == "127.0.0.1"
    assert request.url.port == ada.port
    assert request.url.raw_path == b"/api/brains?x=1%202"
    assert request.headers["authorization"] == f"Bearer {invites.token_of(tmp_path, 'ada')}"
    # The demo's own cookie (the invite) never reaches an Enzo.
    assert "cookie" not in request.headers


async def test_a_change_from_another_website_is_refused(
    tmp_path: Path, front: httpx2.AsyncClient, sent: Sent
) -> None:
    ada = invites.create(tmp_path, "ada")
    front.cookies.set(COOKIE, ada.token)
    other = await front.post("/api/conversations", headers={"origin": "https://evil.example"})
    assert other.status_code == 403
    same_site = await front.post("/api/conversations", headers={"sec-fetch-site": "same-site"})
    assert same_site.status_code == 403
    assert sent == []
    ours = await front.post(
        "/api/conversations", headers={"origin": "https://demo.example"}, json={}
    )
    assert ours.status_code == 200
    (request,) = sent
    assert "origin" not in request.headers  # the Enzo behind sees a request from no page


async def test_a_removed_invite_loses_its_folders(
    tmp_path: Path, front: httpx2.AsyncClient
) -> None:
    ada = invites.create(tmp_path, "ada")
    invites.create(tmp_path, "grace")
    invites.remove(tmp_path, "ada")
    app = front._transport.app  # type: ignore[attr-defined]
    await app.state.visitors.sweep()
    assert not invites.folder(tmp_path, "ada").exists()
    assert invites.folder(tmp_path, "grace").exists()
    assert (await front.get("/", headers={"cookie": f"{COOKIE}={ada.token}"})).status_code == 403
