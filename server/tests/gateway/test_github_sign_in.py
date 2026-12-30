"""GitHub OAuth device flow through the gateway: auth, endpoints, connectors, and rotation."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx2
import pytest
from fastapi import FastAPI
from pydantic import SecretStr

from enzo.accounts import shipped
from enzo.accounts.github import GitHubApp, GitHubSignIn, SignInError
from enzo.accounts.service import GITHUB_NOT_CONFIGURED, AccountsService
from enzo.brain.config import BrainConfig, load_config
from enzo.config import Settings
from enzo.connectors.github import github_tools
from enzo.connectors.mcp import Bearer
from enzo.gateway.app import Connectors, create_app, enable_github
from enzo.gateway.connections import SERVICES
from enzo.tools.registry import ToolRegistry
from tests.accounts.vaults import file_store
from tests.connectors.fake_github import client_for, fake_github
from tests.connectors.fake_github_oauth import FakeClock, FakeGitHubOAuth
from tests.fakes import fake_key


async def accept(_cfg: BrainConfig, _key: str) -> None:
    return None


def github_app(
    tmp_path: Path,
    *,
    client_id: str | None = "Iv1.0123456789abcdef",
    token: str | None = None,
) -> tuple[FastAPI, FakeGitHubOAuth | None, AccountsService]:
    fake = FakeGitHubOAuth(client_id=client_id) if client_id else None
    accounts = AccountsService(load_config(), file_store(tmp_path), accept, services=SERVICES)
    if fake is not None and client_id is not None:
        accounts.enable_github(client_id, fake.client())
    settings = Settings(
        env="test",
        api_token=SecretStr(token) if token else None,
        github_client_id=client_id,
    )
    app = create_app(settings, accounts=accounts)
    return app, fake, accounts


def test_bundled_client_id_can_be_replaced_or_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ENZO_GITHUB_CLIENT_ID", raising=False)
    assert Settings().github_client_id == "Ov23liYdf54Lx3XaNHNb"
    monkeypatch.setenv("ENZO_GITHUB_CLIENT_ID", "custom-app")
    assert Settings().github_client_id == "custom-app"
    monkeypatch.setenv("ENZO_GITHUB_CLIENT_ID", "")
    assert Settings().github_client_id == ""


async def test_methods_advertised_only_when_client_id_configured(tmp_path: Path) -> None:
    app_no_id, _, _ = github_app(tmp_path / "none", client_id=None, token=None)
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app_no_id), base_url="http://enzo"
    ) as c:
        rows = {r["provider"]: r for r in (await c.get("/connections")).json()}
        assert rows["github"]["methods"] == ["api_key"]
        unconfigured = await c.post("/connections/github/sign-in")
        assert unconfigured.status_code == 503

    app_with_id, _, _ = github_app(tmp_path / "with", client_id="Iv1.0123456789abcdef", token=None)
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app_with_id), base_url="http://enzo"
    ) as c:
        rows = {r["provider"]: r for r in (await c.get("/connections")).json()}
        assert rows["github"]["methods"] == ["github", "api_key"]


async def test_sign_in_endpoints_require_auth(tmp_path: Path) -> None:
    app, _, _ = github_app(tmp_path, token="s3cret")
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url="http://enzo"
    ) as c:
        assert (await c.post("/connections/github/sign-in")).status_code == 401
        assert (await c.post("/connections/github/sign-in/abc")).status_code == 401

        auth_headers = {"Authorization": "Bearer s3cret"}
        started = await c.post("/connections/github/sign-in", headers=auth_headers)
        assert started.status_code == 200
        body = started.json()
        assert set(body) == {"login_id", "verification_url", "user_code", "interval", "expires_in"}
        assert "device_code" not in started.text


async def test_gateway_finishes_sign_in_without_client_polling(tmp_path: Path) -> None:
    app, fake, accounts = github_app(tmp_path)
    assert fake is not None
    assert accounts.github is not None
    fake.interval = 1
    connected = asyncio.Event()
    accounts.on_change(lambda provider: connected.set() if provider == "github" else None)
    try:
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url="http://enzo"
        ) as c:
            started = (await c.post("/connections/github/sign-in")).json()
            fake.approve_latest()
            await asyncio.wait_for(connected.wait(), 3)
            url = f"/connections/github/sign-in/{started['login_id']}"
            completion_won = {
                "status": "connected",
                "message": "Signed in to GitHub as octocat.",
                "install_url": None,
            }
            assert (await c.post(url)).json() == completion_won
            assert (await c.delete(url)).json() == completion_won

            started = (await c.post("/connections/github/sign-in")).json()
            url = f"/connections/github/sign-in/{started['login_id']}"
            cancelled = {
                "status": "failed",
                "message": "GitHub sign-in cancelled.",
                "install_url": None,
            }
            assert (await c.delete(url)).json() == cancelled
            status = await c.post(url)
            assert status.json() == cancelled
            assert (await c.delete("/connections/github/sign-in/unknown")).status_code == 404
    finally:
        await accounts.github.close()


async def test_gateway_sign_in_check_sign_out_and_pat_replacement(tmp_path: Path) -> None:
    app, fake, accounts = github_app(tmp_path, token=None)
    assert fake is not None
    assert accounts.github is not None
    clock = FakeClock(100.0)
    now_box = [datetime(2026, 12, 7, 12, 0, tzinfo=UTC)]
    accounts.github._clock = clock.monotonic
    accounts.github._now = lambda: now_box[0]

    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url="http://enzo"
    ) as c:
        assert (await c.post("/connections/github/sign-in/unknown")).status_code == 404

        started = (await c.post("/connections/github/sign-in")).json()
        login_id = started["login_id"]
        assert started["verification_url"] == "https://github.com/login/device"
        assert (started["interval"], started["expires_in"]) == (5, 900)

        p1 = (await c.post(f"/connections/github/sign-in/{login_id}")).json()
        assert p1 == {"status": "pending", "message": None, "install_url": None}

        fake.approve_latest()
        clock.advance(5.0)
        p2 = (await c.post(f"/connections/github/sign-in/{login_id}")).json()
        assert p2 == {
            "status": "connected",
            "message": "Signed in to GitHub as octocat.",
            "install_url": None,
        }

        rows = {r["provider"]: r for r in (await c.get("/connections")).json()}
        assert (rows["github"]["connected"], rows["github"]["method"], rows["github"]["label"]) == (
            True,
            "github",
            "octocat",
        )

        # Check works initially, and transparently rotates near expiry.
        checked = (await c.post("/connections/github/check")).json()
        assert checked == {"ok": True, "detail": "Connected to GitHub as octocat."}

        now_box[0] = now_box[0] + timedelta(seconds=28750)
        checked_rotated = (await c.post("/connections/github/check")).json()
        assert checked_rotated == {"ok": True, "detail": "Connected to GitHub as octocat."}
        assert fake.refreshes == 1

        # Remote revocation detected on check, disconnects account.
        fake.revoke_all()
        checked_revoked = (await c.post("/connections/github/check")).json()
        assert checked_revoked["ok"] is False
        assert "Sign in again: /login github" in (checked_revoked["detail"] or "")
        rows = {r["provider"]: r for r in (await c.get("/connections")).json()}
        assert rows["github"]["connected"] is False

        # Reconnect, then verify sign-out contract and stale request isolation.
        started2 = (await c.post("/connections/github/sign-in")).json()
        fake.approve_latest()
        clock.advance(5.0)
        assert (await c.post(f"/connections/github/sign-in/{started2['login_id']}")).json()[
            "status"
        ] == "connected"
        started_pending = (await c.post("/connections/github/sign-in")).json()

        out = (await c.delete("/connections/github")).json()
        assert out == {
            "method": "github",
            "label": "octocat",
            "remote_sign_out": "not_confirmed",
            "remote_failure": None,
        }
        fake.approve_latest()
        stale_poll = (
            await c.post(f"/connections/github/sign-in/{started_pending['login_id']}")
        ).json()
        assert stale_poll["status"] == "failed"
        rows = {r["provider"]: r for r in (await c.get("/connections")).json()}
        assert rows["github"]["connected"] is False


async def test_connector_resolves_fresh_rotated_token_and_mounts_at_runtime(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeGitHubOAuth(login="octocat")
    now_box = [datetime(2026, 12, 7, 12, 0, tzinfo=UTC)]
    services = {
        "github": replace(
            SERVICES["github"],
            check=lambda _k: asyncio.sleep(0),
        )
    }
    accounts = AccountsService(load_config(), file_store(tmp_path), accept, services=services)
    sign_in = accounts.enable_github(fake.client_id, fake.client())
    assert sign_in is not None
    sign_in._now = lambda: now_box[0]

    server, _ = fake_github()
    seen_rest_auth: list[str] = []

    def rest_handler(request: httpx2.Request) -> httpx2.Response:
        seen_rest_auth.append(request.headers.get("authorization", ""))
        if request.url.path.endswith("/releases") and request.method == "POST":
            return httpx2.Response(
                201, json={"html_url": "https://github.com/octo/site/releases/v1"}
            )
        return httpx2.Response(404)

    registry = ToolRegistry()

    async def tools_with_fake(token: Any, http: httpx2.AsyncClient, **more: Any) -> list[Any]:
        return await github_tools(token, http, connect=lambda: client_for(server), **more)

    monkeypatch.setattr("enzo.gateway.app.github_tools", tools_with_fake)

    async with httpx2.AsyncClient(transport=httpx2.MockTransport(rest_handler)) as rest_http:
        hub = Connectors(registry, accounts, rest_http)
        accounts.on_change(hub.changed)

        await hub.refresh("github")
        assert registry.get("github_create_release") is None

        attempt = await sign_in.start()
        fake.approve_latest()
        await sign_in.poll(attempt.id)
        for _ in range(50):
            if registry.get("github_create_release") is not None:
                break
            await asyncio.sleep(0.01)
        assert registry.get("github_create_release") is not None

        first_token = fake.grants[-1].access_token
        release_tool = registry.get("github_create_release")
        assert release_tool is not None
        await release_tool.handler(release_tool.params(owner="octo", repo="site", tag="v1"))
        assert seen_rest_auth[-1] == f"Bearer {first_token}"

        # Advance past token expiry: connector resolves the rotated token on next use without
        # remounting or caching the stale bearer.
        now_box[0] = now_box[0] + timedelta(seconds=28750)
        await release_tool.handler(release_tool.params(owner="octo", repo="site", tag="v2"))
        rotated_token = fake.grants[-1].access_token
        assert rotated_token != first_token
        assert seen_rest_auth[-1] == f"Bearer {rotated_token}"
        assert fake.refreshes == 1

        # Replacing OAuth with a PAT updates the active bearer and removes OAuth credentials.
        pat = fake_key("github")
        await accounts.connect_api_key("github", pat)
        await release_tool.handler(release_tool.params(owner="octo", repo="site", tag="v3"))
        assert seen_rest_auth[-1] == f"Bearer {pat}"

        # Sign-out unmounts GitHub tools.
        await accounts.sign_out("github")
        for _ in range(50):
            if registry.get("github_create_release") is None:
                break
            await asyncio.sleep(0.01)
        assert registry.get("github_create_release") is None
        await hub.close()


async def test_mcp_bearer_auth_resolves_fresh_token_on_each_request(tmp_path: Path) -> None:
    fake = FakeGitHubOAuth(login="octocat")
    now_box = [datetime(2026, 12, 7, 12, 0, tzinfo=UTC)]
    accounts = AccountsService(load_config(), file_store(tmp_path), accept, services=SERVICES)
    sign_in = accounts.enable_github(fake.client_id, fake.client())
    assert sign_in is not None
    sign_in._now = lambda: now_box[0]

    attempt = await sign_in.start()
    fake.approve_latest()
    await sign_in.poll(attempt.id)
    first_token = fake.grants[-1].access_token

    seen_auth: list[str] = []

    def mcp_handler(request: httpx2.Request) -> httpx2.Response:
        seen_auth.append(request.headers.get("authorization", ""))
        return httpx2.Response(200, json={"ok": True})

    async def require_token() -> str:
        tok = await accounts.github_token()
        assert tok is not None
        return tok

    async with httpx2.AsyncClient(
        auth=Bearer(require_token), transport=httpx2.MockTransport(mcp_handler)
    ) as mcp_http:
        await mcp_http.post("https://api.githubcopilot.com/mcp/")
        now_box[0] = now_box[0] + timedelta(seconds=28750)
        await mcp_http.post("https://api.githubcopilot.com/mcp/")

    rotated_token = fake.grants[-1].access_token
    assert rotated_token != first_token
    assert seen_auth == [f"Bearer {first_token}", f"Bearer {rotated_token}"]


async def test_saved_sign_in_without_client_id_says_why_issue_233(tmp_path: Path) -> None:
    """#233: a GitHub sign-in saved while a client ID was set, then Enzo restarted without one,
    shows as connected but its tools cannot load. Every surface says why and how to fix it."""
    fake = FakeGitHubOAuth(login="octocat")
    before = AccountsService(load_config(), file_store(tmp_path), accept, services=SERVICES)
    sign_in = before.enable_github(fake.client_id, fake.client())
    assert sign_in is not None
    attempt = await sign_in.start()
    fake.approve_latest()
    await sign_in.poll(attempt.id)
    await sign_in.close()

    app, _, accounts = github_app(tmp_path, client_id=None)
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url="http://enzo"
    ) as c:
        rows = {r["provider"]: r for r in (await c.get("/connections")).json()}
        assert (rows["github"]["connected"], rows["github"]["method"]) == (True, "github")
        assert rows["github"]["problem"] == GITHUB_NOT_CONFIGURED
        assert rows["openai"]["problem"] is None
        checked = (await c.post("/connections/github/check")).json()
        assert checked == {"ok": False, "detail": GITHUB_NOT_CONFIGURED}

    def no_network(request: httpx2.Request) -> httpx2.Response:
        raise AssertionError(f"no request expected: {request.url}")

    registry = ToolRegistry()
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(no_network)) as http:
        hub = Connectors(registry, accounts, http)
        await hub.refresh("github")
        assert registry.unusable == {"github": GITHUB_NOT_CONFIGURED}

        accounts.disconnect("github")
        await hub.refresh("github")
        assert registry.unusable == {}
        rows_after = accounts.status()
        assert next(s for s in rows_after if s.provider == "github").problem is None
        await hub.close()


async def test_enzos_github_app_signs_in_and_leads_to_choosing_repositories(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Enzo's own GitHub App (ADR 0113): no client ID to set up, no scopes, no secret; the user
    picks the repositories on GitHub's page."""
    ours = GitHubApp("Iv1.0123456789abcdef", "enzo-agent", "Enzo Test App")
    monkeypatch.setattr(shipped, "GITHUB_APP", ours)
    fake = FakeGitHubOAuth(client_id=ours.client_id)
    fake.installations = 0
    accounts = AccountsService(load_config(), file_store(tmp_path), accept, services=SERVICES)
    settings = Settings(env="test", api_token=None, github_client_id=None)
    enable_github(accounts, settings, fake.client())
    assert accounts.github is not None  # turned on with nothing configured
    app = create_app(settings, accounts=accounts)
    clock = FakeClock(100.0)
    accounts.github._clock = clock.monotonic
    choose = "https://github.com/apps/enzo-agent/installations/new"

    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url="http://enzo"
    ) as c:
        row = next(r for r in (await c.get("/connections")).json() if r["provider"] == "github")
        assert (row["methods"], row["repositories_url"]) == (["github", "api_key"], None)

        login = (await c.post("/connections/github/sign-in")).json()["login_id"]
        assert fake.requests[-1][2] == {"client_id": ours.client_id}  # no scope, no secret
        fake.approve_latest()
        clock.advance(5.0)
        done = (await c.post(f"/connections/github/sign-in/{login}")).json()
        assert (done["status"], done["install_url"]) == ("connected", choose)
        assert "choose the repositories" in done["message"]
        assert "Enzo Test App" in done["message"]  # the name GitHub's page shows
        assert "/login github token" in done["message"]  # the way on when GitHub refuses

        row = next(r for r in (await c.get("/connections")).json() if r["provider"] == "github")
        assert row["repositories_url"] == choose
        checked = (await c.post("/connections/github/check")).json()
        assert checked["ok"]
        assert choose in checked["detail"]
        assert "/login github token" in checked["detail"]

        fake.installations = 1
        checked = (await c.post("/connections/github/check")).json()
        assert checked == {"ok": True, "detail": "Connected to GitHub as octocat."}

        fake.installations = None  # GitHub does not say: never called unfinished
        checked = (await c.post("/connections/github/check")).json()
        assert checked == {"ok": True, "detail": "Connected to GitHub as octocat."}
    await accounts.github.close()


async def test_a_client_id_of_the_users_own_wins_over_enzos_app(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(shipped, "GITHUB_APP", GitHubApp("Iv1.enzo", "enzo-agent", "Enzo Test App"))
    accounts = AccountsService(load_config(), file_store(tmp_path), accept, services=SERVICES)
    fake = FakeGitHubOAuth(client_id="Ov1.mine")
    enable_github(accounts, Settings(env="test", github_client_id="Ov1.mine"), fake.client())
    assert accounts.github is not None
    await accounts.github.start()
    assert fake.requests[-1][2] == {"client_id": "Ov1.mine", "scope": "repo"}


def test_enzo_ships_its_registered_github_app() -> None:
    """The public values from the app's own page at GitHub (registered 2026-12-22)."""
    app = shipped.GITHUB_APP
    assert app is not None
    assert (app.client_id, app.name) == ("Iv23liGZiBgqJJbhhawF", "Enzo Personal Agent")
    assert app.install_url == "https://github.com/apps/enzo-personal-agent/installations/new"


@pytest.mark.parametrize(
    "refusal",
    [
        (200, {"error": "device_flow_disabled"}),
        (200, {"error": "incorrect_client_credentials"}),
        (404, {"error": "Not Found"}),
    ],
)
async def test_a_refusal_of_enzos_own_app_says_what_the_user_can_do(
    tmp_path: Path, refusal: tuple[int, dict[str, object]]
) -> None:
    """Nobody but Enzo's makers can fix Enzo's app: never blame a client ID the user never set."""
    ours = GitHubApp("Iv1.0123456789abcdef", "enzo-agent", "Enzo Test App")
    fake = FakeGitHubOAuth(client_id=ours.client_id)
    fake.start_error = refusal
    sign_in = GitHubSignIn(file_store(tmp_path), ours.client_id, fake.client(), app=ours)
    with pytest.raises(SignInError) as caught:
        await sign_in.start()
    assert "enzo update" in str(caught.value)
    assert "/login github token" in str(caught.value)
    assert "client ID" not in str(caught.value)
    assert "OAuth" not in str(caught.value)
