"""The hosted demo's front door (ADR 0103): an invite reaches its own Enzo, nothing else does."""

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import httpx2
import pytest

from enzo.demo import door as door_module
from enzo.demo import invites
from enzo.demo.door import COOKIE, MOST_BODY_BYTES, MOST_OPEN, DemoFullError, Visitors, door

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


async def test_the_doors_own_pages_cannot_be_framed_by_another_site(
    front: httpx2.AsyncClient,
) -> None:
    page = await front.get("/i/guess", headers={"accept": "text/html"})
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    assert page.headers["x-frame-options"] == "DENY"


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


def visitors_of(app: object) -> Visitors:
    return cast("Visitors", app.state.visitors)  # type: ignore[attr-defined]


async def test_who_the_visitor_says_they_are_never_reaches_their_enzo(
    tmp_path: Path, front: httpx2.AsyncClient, sent: Sent
) -> None:
    """The Enzo behind trusts 127.0.0.1: a visitor's own forwarding headers would let them
    pass as the machine itself."""
    ada = invites.create(tmp_path, "ada")
    front.cookies.set(COOKIE, ada.token)
    claimed = {
        "x-forwarded-for": "127.0.0.1",
        "x-forwarded-host": "localhost",
        "x-forwarded-proto": "http",
        "x-real-ip": "127.0.0.1",
        "forwarded": "for=127.0.0.1",
    }
    assert (await front.get("/api/brains", headers=claimed)).status_code == 200
    (request,) = sent
    assert not set(claimed) & set(request.headers)


async def test_a_body_past_the_limit_never_reaches_an_enzo(
    tmp_path: Path, front: httpx2.AsyncClient, sent: Sent
) -> None:
    ada = invites.create(tmp_path, "ada")
    front.cookies.set(COOKIE, ada.token)
    too_long = {"content-length": str(MOST_BODY_BYTES + 1)}
    assert (await front.post("/api/files", headers=too_long)).status_code == 413
    assert (await front.post("/api/files", headers={"content-length": "-1"})).status_code == 413

    async def chunks() -> AsyncIterator[bytes]:  # no length given: counted as it comes
        for _ in range(MOST_BODY_BYTES // (1024 * 1024) + 1):
            yield b"x" * 1024 * 1024

    assert (await front.post("/api/files", content=chunks())).status_code == 413
    assert all(r.url.path != "/api/files" or not r.content for r in sent)


async def test_a_visitor_with_too_many_requests_open_waits(
    tmp_path: Path, front: httpx2.AsyncClient, sent: Sent
) -> None:
    ada = invites.create(tmp_path, "ada")
    front.cookies.set(COOKIE, ada.token)
    visitors = visitors_of(front._transport.app)  # type: ignore[attr-defined]
    visitors._open["ada"] = MOST_OPEN
    assert (await front.get("/api/brains")).status_code == 429
    visitors._open["ada"] = 0
    assert (await front.get("/api/brains")).status_code == 200
    assert visitors._open["ada"] == 0  # released once the answer was sent


async def test_a_visitor_whose_folders_are_full_can_read_but_not_add(
    tmp_path: Path, front: httpx2.AsyncClient, sent: Sent
) -> None:
    ada = invites.create(tmp_path, "ada")
    front.cookies.set(COOKIE, ada.token)
    visitors_of(front._transport.app).full = {"ada"}  # type: ignore[attr-defined]
    assert (await front.post("/api/files", content=b"x")).status_code == 507
    assert (await front.get("/api/brains")).status_code == 200


async def test_a_cookie_that_is_not_a_token_is_refused_not_an_error(
    tmp_path: Path, front: httpx2.AsyncClient, sent: Sent
) -> None:
    invites.create(tmp_path, "ada")
    answer = await front.get("/", headers={b"cookie": f"{COOKIE}=é".encode()})
    assert answer.status_code == 403
    assert (await front.get("/i/%C3%A9")).status_code == 404


async def test_another_invite_link_asks_before_it_replaces_this_browsers(
    tmp_path: Path, front: httpx2.AsyncClient
) -> None:
    """A page on another site could open someone else's invite in this browser, and then read
    what the visitor types: switching needs a click on the demo's own page."""
    ada = invites.create(tmp_path, "ada")
    grace = invites.create(tmp_path, "grace")
    front.cookies.set(COOKIE, ada.token)
    asked = await front.get(f"/i/{grace.token}")
    assert asked.status_code == 200
    assert "Use this invite instead" in asked.text
    assert "set-cookie" not in asked.headers
    forged = await front.post(f"/i/{grace.token}", headers={"origin": "https://evil.example"})
    assert forged.status_code == 403
    assert "set-cookie" not in forged.headers
    switched = await front.post(f"/i/{grace.token}", headers={"origin": "https://demo.example"})
    assert switched.status_code == 303
    assert switched.headers["set-cookie"].startswith(f"{COOKIE}={grace.token};")
    # The same invite again opens at once.
    front.cookies.set(COOKIE, grace.token)
    assert (await front.get(f"/i/{grace.token}")).status_code == 303


class Process:
    """Stands in for a visitor's Enzo process."""

    def __init__(self) -> None:
        self.returncode: int | None = None
        self.pid = -1

    def terminate(self) -> None:
        self.returncode = 0

    async def wait(self) -> int:
        return self.returncode or 0


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Each visitor's Enzo started, by name; every port is free."""
    names: list[str] = []

    async def start(_self: Visitors, invite: invites.Invite) -> asyncio.subprocess.Process:
        names.append(invite.name)
        await asyncio.sleep(0.01)  # long enough for other requests to arrive meanwhile
        return cast("asyncio.subprocess.Process", Process())

    monkeypatch.setattr(Visitors, "_start", start)
    monkeypatch.setattr(door_module, "_port_free", lambda _port: True)
    return names


def healthy() -> httpx2.AsyncClient:
    return httpx2.AsyncClient(transport=httpx2.MockTransport(lambda _r: httpx2.Response(200)))


async def test_a_pages_first_requests_start_one_enzo(tmp_path: Path, started: list[str]) -> None:
    ada = invites.create(tmp_path, "ada")
    visitors = Visitors(tmp_path, {}, healthy())
    await asyncio.gather(*(visitors.ready(ada) for _ in range(8)))
    assert started == ["ada"]
    assert await visitors.ready(ada)


async def test_no_more_enzos_start_than_the_machine_holds(
    tmp_path: Path, started: list[str]
) -> None:
    ada = invites.create(tmp_path, "ada")
    grace = invites.create(tmp_path, "grace")
    visitors = Visitors(tmp_path, {}, healthy(), most=1)
    await visitors.ready(ada)
    with pytest.raises(DemoFullError):
        await visitors.ready(grace)
    assert started == ["ada"]
    await visitors.stop("ada")
    await visitors.ready(grace)
    assert started == ["ada", "grace"]


async def test_an_enzo_whose_port_is_taken_is_not_started(
    tmp_path: Path, started: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another program on the port would get the visitor's requests and their Enzo's token."""
    monkeypatch.setattr(door_module, "_port_free", lambda _port: False)
    ada = invites.create(tmp_path, "ada")
    assert not await Visitors(tmp_path, {}, healthy()).ready(ada)
    assert started == []


async def test_a_visitor_who_left_has_their_enzo_stopped(
    tmp_path: Path, started: list[str]
) -> None:
    ada = invites.create(tmp_path, "ada")
    now = [0.0]
    visitors = Visitors(tmp_path, {}, healthy(), idle_s=60, clock=lambda: now[0])
    await visitors.ready(ada)
    with visitors.opened("ada"):  # an open page keeps it running
        now[0] = 1000
        await visitors.sweep()
        assert visitors._alive() == ["ada"]
    now[0] = 1030
    await visitors.sweep()
    assert visitors._alive() == ["ada"]
    now[0] = 1061
    await visitors.sweep()
    assert visitors._alive() == []
    assert invites.folder(tmp_path, "ada").exists()  # their chats stay for the next visit


async def test_an_expired_invite_has_its_enzo_stopped_and_its_folders_kept(
    tmp_path: Path, started: list[str]
) -> None:
    ada = invites.create(tmp_path, "ada")
    visitors = Visitors(tmp_path, {}, healthy())
    await visitors.ready(ada)
    assert visitors._alive() == ["ada"]
    records = json.loads((tmp_path / invites.INVITES).read_text(encoding="utf-8"))
    records[0]["expires"] = (datetime.now(UTC) - timedelta(seconds=1)).isoformat()
    (tmp_path / invites.INVITES).write_text(json.dumps(records), encoding="utf-8")
    await visitors.sweep()
    assert visitors._alive() == []
    assert invites.folder(tmp_path, "ada").exists()


async def test_a_missing_invites_file_deletes_no_one(tmp_path: Path) -> None:
    invites.create(tmp_path, "ada")
    (tmp_path / invites.INVITES).unlink()
    await Visitors(tmp_path, {}, healthy()).sweep()
    assert invites.folder(tmp_path, "ada").exists()
