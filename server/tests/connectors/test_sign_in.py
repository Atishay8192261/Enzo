"""Signing in to an MCP server instead of pasting a key (ADR 0098): the attempt, the browser's
return, tokens only in the vault, refresh saved back, and "sign in again" when it ends. The
server is a fake OAuth-protected MCP server (tests/connectors/oauth_server.py) over real HTTP."""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
import uvicorn
from pydantic import ValidationError

from enzo.connectors.custom import RESERVED, CustomError, ServerSpec, check_key
from enzo.connectors.mcp import ConnectorError
from enzo.connectors.sign_in import SignInStorage
from enzo.gateway.custom_connectors import UserConnectors
from enzo.store.repository import Store
from enzo.tools.registry import ToolRegistry
from tests.connectors.notes_server import Notes
from tests.connectors.oauth_server import OAuth, oauth_notes_app
from tests.connectors.test_custom import READS, app_with, connectors
from tests.fakes import fake_key
from tests.gateway.test_api import service
from tests.schedule.test_delivery import free_port, until


@asynccontextmanager
async def oauth_notes(oauth: OAuth) -> AsyncIterator[str]:
    port = free_port()
    config = uvicorn.Config(
        oauth_notes_app(Notes(), oauth), host="127.0.0.1", port=port, log_config=None
    )
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve())
    await until(lambda: server.started)
    try:
        yield f"http://127.0.0.1:{port}/mcp"
    finally:
        server.should_exit = True
        await task


def body(url: str) -> dict[str, object]:
    return {"name": "notes", "url": url, "sign_in": True}


async def consent(app: httpx2.AsyncClient, started: dict[str, str]) -> httpx2.Response:
    """What the person does: open Enzo's link, say yes on the server's page, come back."""
    go = await app.get(f"/auth/mcp/{started['login_id']}")
    assert go.status_code == 302
    assert go.headers["referrer-policy"] == "no-referrer"
    async with httpx2.AsyncClient() as browser:
        approved = await browser.get(go.headers["location"])
    back = parse_qs(urlsplit(approved.headers["location"]).query)
    return await app.get("/auth/mcp/callback", params={k: v[0] for k, v in back.items()})


def held(custom: UserConnectors) -> dict[str, object]:
    found: dict[str, object] = json.loads(custom.servers.key("notes") or "{}")
    return found


async def test_signing_in_shows_the_tools_and_saves_the_tokens_only_in_the_vault(
    store: Store, tmp_path: Path
) -> None:
    oauth, custom = OAuth(), connectors(tmp_path)
    async with oauth_notes(oauth) as url, app_with(service(store, {}), custom) as c:
        started = (await c.post("/connectors/sign-in", json=body(url))).json()
        assert started["url"] == f"http://127.0.0.1:8787/auth/mcp/{started['login_id']}"
        pending = (await c.get(f"/connectors/sign-in/{started['login_id']}")).json()
        assert pending["status"] == "pending"

        page = await consent(c, started)
        assert page.status_code == 200
        assert "Signed in to Enzo" in page.text
        assert not any(t in page.text for t in oauth.access)  # no token reaches the page
        done = (await c.get(f"/connectors/sign-in/{started['login_id']}")).json()
        assert done["status"] == "connected"
        tools = {x["name"]: x["changes"] for x in done["preview"]["tools"]}
        assert tools == {"search_notes": False, "add_note": True, "show_env": False}
        assert (await c.get("/connectors")).json() == []  # nothing saved yet

        spec = {**body(url), "reads": list(READS), "login_id": started["login_id"]}
        added = await c.post("/connectors", json=spec)
        assert added.status_code == 200, added.text
        assert added.json()["state"] == "working"
        assert (added.json()["sign_in"], added.json()["has_key"]) == (True, False)
        assert oauth.clients[0]["client_name"] == "Enzo"
        assert oauth.clients[0]["token_endpoint_auth_method"] == "none"
        assert oauth.clients[0]["redirect_uris"] == ["http://127.0.0.1:8787/auth/mcp/callback"]
        again = await c.get("/auth/mcp/callback", params={"state": "x", "code": "y"})
        assert again.status_code == 400

    config = custom.servers.path.read_text()
    assert json.loads(config)[0]["sign_in"] is True
    tokens = held(custom)["tokens"]
    assert isinstance(tokens, dict)
    assert tokens["access_token"] in oauth.access
    assert tokens["refresh_token"] in oauth.refresh
    assert not any(t in config for t in (*oauth.access, *oauth.refresh))  # the config holds none
    assert "client_id" in json.dumps(held(custom)["client"])
    custom.remove("notes")
    assert custom.servers.key("notes") is None


async def test_a_wrong_or_repeated_state_connects_nothing(store: Store, tmp_path: Path) -> None:
    oauth, custom = OAuth(), connectors(tmp_path)
    async with oauth_notes(oauth) as url, app_with(service(store, {}), custom) as c:
        started = (await c.post("/connectors/sign-in", json=body(url))).json()
        wrong = await c.get("/auth/mcp/callback", params={"state": "guess", "code": "x"})
        assert wrong.status_code == 400
        assert "unknown or expired" in wrong.text
        assert (await c.get("/auth/mcp/callback")).status_code == 400  # no state at all
        odd = await c.get("/auth/mcp/callback", params={"state": "\u00e9t\u00e9", "code": "x"})
        assert odd.status_code == 400  # not ASCII: refused, not a server error
        status = (await c.get(f"/connectors/sign-in/{started['login_id']}")).json()
        assert status["status"] == "pending"
        refused = await c.post("/connectors", json={**body(url), "login_id": started["login_id"]})
        assert refused.status_code == 422  # not signed in: nothing saved
        assert custom.servers.all() == []
        assert custom.servers.key("notes") is None
        assert (await c.get("/auth/mcp/nope")).status_code == 200  # the "expired" page
        assert (await c.get("/connectors/sign-in/nope")).status_code == 404


async def test_a_cancelled_sign_in_says_so(store: Store, tmp_path: Path) -> None:
    custom = connectors(tmp_path)
    async with oauth_notes(OAuth()) as url, app_with(service(store, {}), custom) as c:
        started = (await c.post("/connectors/sign-in", json=body(url))).json()
        go = await c.get(f"/auth/mcp/{started['login_id']}")
        state = parse_qs(urlsplit(go.headers["location"]).query)["state"][0]
        page = await c.get("/auth/mcp/callback", params={"state": state, "error": "access_denied"})
        assert page.status_code == 400
        assert "cancelled" in page.text
        status = (await c.get(f"/connectors/sign-in/{started['login_id']}")).json()
        assert status["status"] == "failed"


async def test_a_server_without_registration_says_to_use_a_key(
    store: Store, tmp_path: Path
) -> None:
    custom = connectors(tmp_path)
    async with oauth_notes(OAuth(registration=False)) as url:
        async with app_with(service(store, {}), custom) as c:
            r = await c.post("/connectors/sign-in", json=body(url))
        assert r.status_code == 422
        assert (
            r.json()["detail"] == "This server needs a client registered by hand; use a key for now"
        )


async def test_a_server_that_asks_to_sign_in_says_how(store: Store, tmp_path: Path) -> None:
    custom = connectors(tmp_path)
    async with oauth_notes(OAuth()) as url, app_with(service(store, {}), custom) as c:
        r = await c.post("/connectors/check", json={"name": "notes", "url": url})
        assert r.status_code == 422
        assert "This server asks you to sign in: add it again with Sign in" in r.json()["detail"]
        assert (await c.post("/connectors/check", json=body(url))).status_code == 422


def test_signing_in_is_for_a_url_without_a_key_or_header() -> None:
    assert ServerSpec(name="notes", url="https://x.example/mcp", sign_in=True).sign_in
    with pytest.raises(ValidationError, match="signing in is for a URL"):
        ServerSpec(name="notes", command="notes-server", sign_in=True)
    with pytest.raises(ValidationError, match="signing in is for a URL"):
        ServerSpec(name="notes", url="https://x.example/mcp", header="X-Key", sign_in=True)
    spec = ServerSpec(name="notes", url="https://x.example/mcp", sign_in=True)
    with pytest.raises(CustomError, match="not both"):
        check_key(spec, fake_key("notes"))
    assert RESERVED  # the reserved names are unchanged


async def test_a_refreshed_token_is_saved_back_to_the_vault(store: Store, tmp_path: Path) -> None:
    oauth, custom = OAuth(), connectors(tmp_path)
    async with oauth_notes(oauth) as url, app_with(service(store, {}), custom) as c:
        started = (await c.post("/connectors/sign-in", json=body(url))).json()
        await consent(c, started)
        spec = {**body(url), "reads": list(READS), "login_id": started["login_id"]}
        assert (await c.post("/connectors", json=spec)).status_code == 200
        before = held(custom)
        # Enzo restarts after the access token ran out: only the refresh token is good.
        old = json.loads(custom.servers.key("notes") or "{}")
        old["expires_at"] = 1.0
        custom.servers.keep("notes", json.dumps(old))
        oauth.access.clear()

        restarted = UserConnectors(custom.servers, ToolRegistry([]), cwd=tmp_path)
        assert (await restarted.check("notes")).state == "working"  # type: ignore[union-attr]
        assert oauth.refreshed == 1
        assert oauth.last_refresh["refresh_token"] == before["tokens"]["refresh_token"]  # type: ignore[index]
        after = held(restarted)
        assert after["tokens"] != before["tokens"]
        assert after["tokens"]["access_token"] in oauth.access  # type: ignore[index]
        assert after["client"] == before["client"]  # registered once


async def test_a_refused_refresh_stops_with_sign_in_again_and_a_check_signs_in_again(
    store: Store, tmp_path: Path
) -> None:
    oauth, custom = OAuth(), connectors(tmp_path)
    async with oauth_notes(oauth) as url, app_with(service(store, {}), custom) as c:
        started = (await c.post("/connectors/sign-in", json=body(url))).json()
        await consent(c, started)
        spec = {**body(url), "reads": list(READS), "login_id": started["login_id"]}
        assert (await c.post("/connectors", json=spec)).status_code == 200
        first = held(custom)["tokens"]

        oauth.revoke()  # the person revoked Enzo's access at the provider
        oauth.refuse_refresh = True
        live = custom._live["notes"]
        with pytest.raises(ConnectorError) as stopped:
            await live.call("search_notes", {"query": "x"})
        assert stopped.value.stop == "auth"
        assert "sign in again with /connectors check notes" in (live.stopped or "")
        states = {s.name: s for s in custom.statuses()}
        assert states["notes"].state == "stopped"

        out = (await c.post("/connectors/notes/check")).json()  # a plain reconnect still fails
        assert out["state"] == "failed"
        assert (
            "sign in again: Settings, Connections (terminal: /connectors check notes)"
            in out["detail"]
        )

        oauth.refuse_refresh = False
        again = (await c.post("/connectors/notes/sign-in")).json()  # a check: a new attempt
        assert again["url"].startswith("http://127.0.0.1:8787/auth/mcp/")
        assert (await consent(c, again)).status_code == 200
        done = (await c.get(f"/connectors/sign-in/{again['login_id']}")).json()
        assert done["status"] == "connected"
        assert held(custom)["tokens"] != first
        assert (await c.get("/connectors")).json()[0]["state"] == "working"
        assert [s.name for s in custom.servers.all()] == ["notes"]
        assert (await c.post("/connectors/nope/sign-in")).status_code == 404


async def test_a_server_with_a_key_has_no_sign_in_to_start(store: Store, tmp_path: Path) -> None:
    custom = connectors(tmp_path)
    async with oauth_notes(OAuth()) as url, app_with(service(store, {}), custom) as c:
        custom.servers.add(ServerSpec(name="notes", url=url), fake_key("notes"), reads=READS)
        r = await c.post("/connectors/notes/sign-in")
        assert r.status_code == 422
        assert "uses a key" in r.json()["detail"]


async def test_storage_hands_the_sdk_the_refresh_token_alone_once_the_access_token_ran_out() -> (
    None
):
    saved: list[str] = []
    storage = SignInStorage(None, saved.append)
    from mcp.shared.auth import OAuthToken  # noqa: PLC0415

    await storage.set_tokens(OAuthToken(access_token="a", refresh_token="r", expires_in=1))
    assert (await storage.get_tokens()).access_token == "a"  # type: ignore[union-attr]
    loaded = SignInStorage(saved[-1])
    loaded._held.expires_at = 1.0
    again = await loaded.get_tokens()
    assert again is not None
    assert (again.access_token, again.refresh_token) == ("", "r")
