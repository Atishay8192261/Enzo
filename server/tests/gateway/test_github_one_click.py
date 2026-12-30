"""Sign in with GitHub in one click (ADR 0127), through the real gateway app: GitHub's page, the way
back, choosing repositories, and everything that can go wrong. GitHub is a fake that checks PKCE,
the client secret and the return address (tests/connectors/fake_github_oauth.py)."""

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
from fastapi import FastAPI
from pydantic import SecretStr

from enzo.accounts import shipped
from enzo.accounts.github import (
    BROWSER_TTL_S,
    CHOOSE_TTL_S,
    MAX_ATTEMPTS,
    SECRET_REFUSED,
    GitHubApp,
    GitHubSignIn,
)
from enzo.accounts.service import AccountsService
from enzo.accounts.store import GitHubCredential
from enzo.accounts.vault import generate_key
from enzo.brain.config import BrainConfig, load_config
from enzo.brain.errors import AuthError
from enzo.config import Settings
from enzo.gateway.app import create_app, enable_github
from enzo.gateway.connections import SERVICES
from tests.accounts.vaults import file_store
from tests.connectors.fake_github_oauth import FakeClock, FakeGitHubOAuth, refresh_requests
from tests.fakes import fake_key

SECRET = fake_key("github-app-secret")
OURS = GitHubApp("Iv1.0123456789abcdef", "enzo-agent", "Enzo Test App")
CHOOSE = "https://github.com/apps/enzo-agent/installations/new"
#: The vault's key: a second gateway in the same folder reads what the first one saved.
KEY = generate_key()
SIGN_IN = "/connections/github/sign-in"
CALLBACK = "/auth/github/callback"
INSTALLED = "/auth/github/installed"


async def accept(_cfg: BrainConfig, _key: str) -> None:
    return None


@dataclass
class Enzo:
    """One running gateway, the fake GitHub, and the browser and app that talk to it."""

    c: httpx2.AsyncClient
    app: FastAPI
    github: FakeGitHubOAuth
    accounts: AccountsService
    clock: FakeClock
    now: list[datetime]

    @property
    def sign_in(self) -> GitHubSignIn:
        assert self.accounts.github is not None
        return self.accounts.github

    async def start(self) -> dict[str, Any]:
        """Press Continue with GitHub in an app on this computer."""
        started = await self.c.post(SIGN_IN, json={"browser": True})
        assert started.status_code == 200, started.text
        body: dict[str, Any] = started.json()
        return body

    async def github_page(self, started: dict[str, Any]) -> str:
        """Where the short local link sends the browser."""
        go = await self.c.get(urlsplit(started["url"]).path)
        assert go.status_code == 302, go.text
        assert go.headers["referrer-policy"] == "no-referrer"
        assert go.headers["cache-control"] == "no-store"
        return str(go.headers["location"])

    async def status(self, started: dict[str, Any]) -> dict[str, Any]:
        body: dict[str, Any] = (await self.c.post(f"{SIGN_IN}/{started['login_id']}")).json()
        return body

    async def approve(self, started: dict[str, Any]) -> httpx2.Response:
        back = self.github.consent(await self.github_page(started))
        return await self.c.get(CALLBACK, params=back)

    async def row(self) -> dict[str, Any]:
        rows = (await self.c.get("/connections")).json()
        return next(r for r in rows if r["provider"] == "github")


@asynccontextmanager
async def running(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    port: int = 8787,
    secret: str | None = SECRET,
    github: FakeGitHubOAuth | None = None,
) -> AsyncIterator[Enzo]:
    monkeypatch.setattr(shipped, "GITHUB_APP", OURS)
    release = {"github_client_secret": secret} if secret else {}
    monkeypatch.setattr("enzo.tui.release_meta", lambda: release)
    fake = github or FakeGitHubOAuth(client_id=OURS.client_id)
    fake.client_secret = fake.client_secret or SECRET
    accounts = AccountsService(load_config(), file_store(tmp_path, KEY), accept, services=SERVICES)
    settings = Settings(env="test", api_token=None, github_client_id=None, port=port)
    enable_github(accounts, settings, fake.client())
    assert accounts.github is not None
    clock, now = FakeClock(100.0), [datetime(2026, 12, 24, 12, 0, tzinfo=UTC)]
    accounts.github._clock = clock.monotonic
    accounts.github._now = lambda: now[0]
    app = create_app(settings, accounts=accounts)
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url="http://enzo"
    ) as c:
        yield Enzo(c, app, fake, accounts, clock, now)
    await accounts.github.close()


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("enzo.accounts.github.LOOK_AGAIN_S", 0.0)


# ---------- it works ----------


async def test_press_choose_approve_and_land_back_in_enzo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    async with running(tmp_path, monkeypatch) as enzo:
        enzo.github.installations = 0
        assert (await enzo.row())["one_click"] is True

        started = await enzo.start()
        assert started["url"] == f"http://127.0.0.1:8787/auth/github/{started['login_id']}"
        assert (started["user_code"], started["verification_url"]) == ("", "")  # nothing to type
        assert enzo.github.requests == []  # and no code was asked for
        assert await enzo.status(started) == {
            "status": "pending",
            "message": None,
            "install_url": None,
        }

        page = await enzo.github_page(started)
        asked = parse_qs(urlsplit(page).query)
        assert set(asked) == {
            "client_id",
            "redirect_uri",
            "state",
            "code_challenge",
            "code_challenge_method",
        }
        back = await enzo.approve(started)
        # Signed in, no repository yet: the same tab goes on to GitHub's page for that.
        assert (back.status_code, back.headers["location"]) == (302, CHOOSE)
        waiting = await enzo.status(started)
        assert (waiting["status"], waiting["install_url"]) == ("pending", CHOOSE)
        assert waiting["message"].startswith("Signed in to GitHub as octocat. One step left")
        assert (await enzo.row())["connected"] is True  # already usable, whatever comes next

        enzo.github.installations = 1
        end = await enzo.c.get(INSTALLED, params={"installation_id": "1", "setup_action": "x"})
        assert end.status_code == 200
        assert "Signed in to GitHub as octocat. You can close this tab" in end.text
        assert await enzo.status(started) == {
            "status": "connected",
            "message": "Signed in to GitHub as octocat.",
            "install_url": None,
        }

        credential = enzo.sign_in.credential()
        assert credential is not None
        assert (credential.login, credential.flow) == ("octocat", "browser")
        assert credential.refresh_token is not None
        index = (tmp_path / "connections.json").read_text()
        # Not the test's own browser, whose client logs the address it opens.
        logged = "\n".join(m for m in caplog.messages if "http://enzo/" not in m)
        exchange = next(form for _, _, form in enzo.github.requests if "code" in form)
        for hidden in (
            SECRET,
            exchange["code"],
            exchange["code_verifier"],
            credential.access_token.get_secret_value(),
            credential.refresh_token.get_secret_value(),
        ):
            assert hidden not in logged
            assert hidden not in index
            assert hidden not in page
            assert hidden not in back.text + end.text + json.dumps(waiting)
        assert SECRET not in repr(enzo.sign_in._app)


async def test_with_the_app_already_installed_there_is_one_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with running(tmp_path, monkeypatch) as enzo:
        started = await enzo.start()
        back = await enzo.approve(started)
        assert back.status_code == 200
        assert "Signed in to Enzo" in back.text
        assert (await enzo.status(started))["status"] == "connected"


async def test_the_app_sees_the_choice_without_the_browser_coming_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with running(tmp_path, monkeypatch) as enzo:
        enzo.github.installations = 0
        started = await enzo.start()
        await enzo.approve(started)
        looks = len(enzo.github.requests)
        for _ in range(5):  # the app asks Enzo every second; Enzo asks GitHub every three
            assert (await enzo.status(started))["status"] == "pending"
        assert len(enzo.github.requests) == looks + 1
        enzo.github.installations = 1
        enzo.clock.advance(3)
        assert (await enzo.status(started))["status"] == "connected"


async def test_on_the_other_port_a_link_leads_to_the_repositories(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """GitHub knows 8788 too, but an app has one setup URL: the last page may not open."""
    async with running(tmp_path, monkeypatch, port=8788) as enzo:
        enzo.github.installations = 0
        started = await enzo.start()
        assert started["url"].startswith("http://127.0.0.1:8788/auth/github/")
        back = await enzo.approve(started)
        assert back.status_code == 200
        assert CHOOSE in back.text
        assert "last page doesn&#x27;t open" in back.text
        assert (await enzo.status(started))["status"] == "pending"


# ---------- the state, and who may finish a sign-in ----------


async def test_a_wrong_missing_or_used_state_does_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with running(tmp_path, monkeypatch) as enzo:
        started = await enzo.start()
        good = enzo.github.consent(await enzo.github_page(started))
        for params in (
            {"code": good["code"]},
            {"code": good["code"], "state": ""},
            {"code": good["code"], "state": good["state"] + "x"},
            {"code": good["code"], "state": "é"},
            {"error": "access_denied", "state": "made-up"},
        ):
            page = await enzo.c.get(CALLBACK, params=params)
            assert page.status_code == 400
            assert "unknown or expired" in page.text
        assert enzo.github.requests == []  # GitHub never heard of the code
        assert (await enzo.status(started))["status"] == "pending"

        assert (await enzo.c.get(CALLBACK, params=good)).status_code == 200
        enzo.github.requests.clear()
        again = await enzo.c.get(CALLBACK, params=good)  # the same address a second time
        assert again.status_code == 400
        assert enzo.github.requests == []
        # Its short link is over too.
        assert "expired" in (await enzo.c.get(urlsplit(started["url"]).path)).text


async def test_a_code_from_another_sign_in_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PKCE: a code GitHub gave for one press can't be swapped in for another."""
    async with running(tmp_path, monkeypatch) as enzo:
        mine, theirs = await enzo.start(), await enzo.start()
        good = enzo.github.consent(await enzo.github_page(mine))
        other = enzo.github.consent(await enzo.github_page(theirs))
        page = await enzo.c.get(CALLBACK, params={**good, "code": other["code"]})
        assert page.status_code == 400
        assert (await enzo.status(mine))["status"] == "failed"
        assert (await enzo.row())["connected"] is False


async def test_the_return_from_choosing_is_never_believed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with running(tmp_path, monkeypatch) as enzo:
        made_up = {"installation_id": "123", "setup_action": "install", "state": "x", "code": "y"}
        nobody = await enzo.c.get(INSTALLED, params=made_up)
        assert nobody.status_code == 200
        assert "Signed in" not in nobody.text
        assert enzo.github.requests == []  # a page that opens this address makes Enzo ask nothing

        enzo.github.installations = 0
        started = await enzo.start()
        early = await enzo.c.get(INSTALLED, params=made_up)  # nobody has approved yet
        assert "You can go back to Enzo" in early.text
        assert (await enzo.status(started))["status"] == "pending"
        await enzo.approve(started)
        page = await enzo.c.get(INSTALLED, params=made_up)
        assert "No repository yet" in page.text
        # Any website can open that address, so it never ends the wait either.
        left = await enzo.status(started)
        assert (left["status"], left["install_url"]) == ("pending", CHOOSE)
        assert "an owner may have to approve it" in left["message"]
        enzo.github.installations = 1
        enzo.clock.advance(5)
        assert (await enzo.status(started))["status"] == "connected"


async def test_a_website_opening_the_return_address_again_and_again_costs_one_question(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("enzo.accounts.github.LOOK_AGAIN_S", 0.01)
    async with running(tmp_path, monkeypatch) as enzo:
        enzo.github.installations = 0
        started = await enzo.start()
        await enzo.approve(started)
        before = len(enzo.github.requests)
        await asyncio.gather(*(enzo.c.get(INSTALLED) for _ in range(20)))
        assert len(enzo.github.requests) - before == 1
        assert (await enzo.status(started))["status"] == "pending"


async def test_the_browser_routes_open_without_the_token_and_the_others_do_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with running(tmp_path, monkeypatch) as enzo:
        app = create_app(
            Settings(env="test", api_token=SecretStr("s3cret"), github_client_id=None),
            accounts=enzo.accounts,
        )
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url="http://enzo"
        ) as c:
            assert (await c.post(SIGN_IN, json={"browser": True})).status_code == 401
            assert (await c.post(f"{SIGN_IN}/x")).status_code == 401
            assert (await c.delete(f"{SIGN_IN}/x")).status_code == 401
            assert (await c.get(CALLBACK)).status_code == 400
            assert (await c.get(INSTALLED)).status_code == 200


# ---------- the user changes their mind ----------


async def test_cancelling_at_github_or_in_enzo_connects_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with running(tmp_path, monkeypatch) as enzo:
        started = await enzo.start()
        refused = enzo.github.consent(await enzo.github_page(started), error="access_denied")
        page = await enzo.c.get(CALLBACK, params=refused)
        assert page.status_code == 400
        assert "cancelled, so nothing was connected" in page.text
        assert (await enzo.status(started))["status"] == "failed"

        started = await enzo.start()
        back = enzo.github.consent(await enzo.github_page(started))
        gone = (await enzo.c.delete(f"{SIGN_IN}/{started['login_id']}")).json()
        assert (gone["status"], gone["message"]) == ("failed", "GitHub sign-in cancelled.")
        # The page left open in the browser connects nothing now.
        assert (await enzo.c.get(CALLBACK, params=back)).status_code == 400
        assert (await enzo.row())["connected"] is False


async def test_words_from_github_are_never_repeated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with running(tmp_path, monkeypatch) as enzo:
        started = await enzo.start()
        await enzo.github_page(started)
        state = next(iter(enzo.sign_in._attempts.values())).state
        page = await enzo.c.get(
            CALLBACK,
            params={
                "state": state,
                "error": "<b>Call 555</b>",
                "error_description": "Send your password to evil.example",
            },
        )
        assert page.status_code == 400
        assert "<b>" not in page.text.split("<h1>")[1]
        assert "evil" not in page.text + (await enzo.status(started))["message"]
        assert "/login github code" in (await enzo.status(started))["message"]


async def test_a_closed_tab_ends_by_itself(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async with running(tmp_path, monkeypatch) as enzo:
        started = await enzo.start()
        late = enzo.github.consent(await enzo.github_page(started))
        assert started["expires_in"] > BROWSER_TTL_S + CHOOSE_TTL_S  # Enzo says it, not the app
        enzo.clock.advance(BROWSER_TTL_S)
        assert "expired" in (await enzo.c.get(urlsplit(started["url"]).path)).text
        assert await enzo.status(started) == {
            "status": "failed",
            "message": "That GitHub sign-in expired. Start again: /login github",
            "install_url": None,
        }
        assert (await enzo.c.get(CALLBACK, params=late)).status_code == 400
        assert (await enzo.row())["connected"] is False


async def test_coming_back_too_late_is_refused_even_if_nobody_looked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with running(tmp_path, monkeypatch) as enzo:
        started = await enzo.start()
        late = enzo.github.consent(await enzo.github_page(started))
        enzo.clock.advance(BROWSER_TTL_S + 1)
        assert "expired" in (await enzo.c.get(CALLBACK, params=late)).text
        assert enzo.github.requests == []


@pytest.mark.parametrize("how", ["closed the tab", "not now"])
async def test_no_repository_chosen_keeps_the_sign_in_and_says_what_is_left(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    async with running(tmp_path, monkeypatch) as enzo:
        enzo.github.installations = 0
        started = await enzo.start()
        await enzo.approve(started)
        if how == "not now":
            done = (await enzo.c.delete(f"{SIGN_IN}/{started['login_id']}")).json()
        else:
            enzo.clock.advance(CHOOSE_TTL_S)
            done = await enzo.status(started)
        assert (done["status"], done["install_url"]) == ("connected", CHOOSE)
        assert "One step left: choose the repositories" in done["message"]
        assert await enzo.status(started) == done  # and it stays readable
        row = await enzo.row()
        assert (row["connected"], row["repositories_url"]) == (True, CHOOSE)


async def test_signing_out_while_choosing_stops_the_wait(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with running(tmp_path, monkeypatch) as enzo:
        enzo.github.installations = 0
        started = await enzo.start()
        await enzo.approve(started)
        pending = await enzo.start()
        back = enzo.github.consent(await enzo.github_page(pending))
        out = (await enzo.c.delete("/connections/github")).json()
        assert (out["method"], out["remote_sign_out"]) == ("github", "confirmed")
        assert enzo.sign_in.credential() is None
        enzo.github.requests.clear()
        enzo.clock.advance(5)
        assert await enzo.status(started) == {
            "status": "failed",
            "message": "GitHub sign-in cancelled.",
            "install_url": None,
        }
        await enzo.c.get(INSTALLED)
        # A sign-in begun before the sign-out can't connect after it.
        assert (await enzo.c.get(CALLBACK, params=back)).status_code == 400
        assert (await enzo.status(pending))["status"] == "failed"
        assert enzo.github.requests == []
        assert (await enzo.row())["connected"] is False


async def test_signing_out_while_github_answers_wins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with running(tmp_path, monkeypatch) as enzo:
        started = await enzo.start()
        back = enzo.github.consent(await enzo.github_page(started))
        asked, answer = asyncio.Event(), asyncio.Event()

        async def slow(request: httpx2.Request) -> httpx2.Response:
            if request.url.path == "/user":
                asked.set()
                await answer.wait()
            return enzo.github.handle(request)

        async with httpx2.AsyncClient(transport=httpx2.MockTransport(slow)) as http:
            enzo.sign_in._http = http
            coming = asyncio.create_task(enzo.c.get(CALLBACK, params=back))
            await asyncio.wait_for(asked.wait(), 3)
            await enzo.sign_in.sign_out()
            answer.set()
            assert (await coming).status_code == 400
        assert enzo.sign_in.credential() is None


# ---------- where a browser can't come back: a code to type ----------


@pytest.mark.parametrize(
    ("port", "secret"),
    [(8787, None), (8787, "bad secret"), (9123, SECRET)],
    ids=["no secret", "unreadable secret", "a port GitHub does not know"],
)
async def test_a_code_where_the_browser_cannot_come_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, port: int, secret: str | None
) -> None:
    async with running(tmp_path, monkeypatch, port=port, secret=secret) as enzo:
        assert (await enzo.row())["one_click"] is False
        started = await enzo.start()
        assert started["url"] is None
        assert started["user_code"].startswith("WDJB-")
        assert started["verification_url"] == "https://github.com/login/device"
        enzo.github.approve_latest()
        enzo.clock.advance(5)
        assert (await enzo.status(started))["status"] == "connected"
        credential = enzo.sign_in.credential()
        assert credential is not None
        assert credential.flow == "device"


async def test_an_app_that_did_not_ask_for_the_browser_gets_a_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The terminal app over SSH, the web app on a phone, and any app from before 0.4.2."""
    async with running(tmp_path, monkeypatch) as enzo:
        for body in (None, {}, {"browser": False}):
            started = (await enzo.c.post(SIGN_IN, json=body)).json()
            assert started["url"] is None
            assert started["user_code"]


async def test_a_client_id_of_the_users_own_keeps_the_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("enzo.tui.release_meta", lambda: {"github_client_secret": SECRET})
    accounts = AccountsService(load_config(), file_store(tmp_path), accept, services=SERVICES)
    fake = FakeGitHubOAuth(client_id="Ov1.mine")
    enable_github(accounts, Settings(env="test", github_client_id="Ov1.mine"), fake.client())
    assert accounts.github is not None
    assert accounts.github.one_click is False


def test_the_secret_comes_from_the_release_or_the_environment(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def found(meta: dict[str, Any] | None, env: str | None = None) -> str | None:
        monkeypatch.setattr("enzo.tui.release_meta", lambda: meta)
        app = shipped.shipped_github(SecretStr(env) if env is not None else None)
        assert app is not None
        return app.client_secret.get_secret_value() if app.client_secret else None

    assert found(None) is None
    assert found({}) is None
    assert found({"github_client_secret": SECRET}) == SECRET
    assert found({"github_client_secret": SECRET}, fake_key("other-secret")) == fake_key(
        "other-secret"
    )
    assert found({"github_client_secret": SECRET}, " \n") == SECRET
    for broken in ("short", "with a space in it ok", 12, [SECRET]):
        caplog.clear()
        assert found({"github_client_secret": broken}) is None
        assert str(broken) not in caplog.text
    monkeypatch.setattr(shipped, "GITHUB_APP", None)
    assert shipped.shipped_github(SecretStr(SECRET)) is None


# ---------- GitHub says no ----------


@pytest.mark.parametrize(
    ("answer", "said"),
    [
        ((200, {"error": "incorrect_client_credentials"}), SECRET_REFUSED),
        ((200, {"error": "bad_verification_code"}), "expired. Start again"),
        ((200, {"error": "redirect_uri_mismatch"}), "could not finish the sign-in"),
        ((502, {}), "could not finish the sign-in (502)"),
        ((429, {}), "GitHub is busy right now"),
        ((200, {}), "no access token"),
        ((200, {"access_token": "ghu_x", "expires_in": "soon"}), "invalid expiry"),
    ],
)
async def test_a_refused_exchange_says_why_and_connects_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    answer: tuple[int, dict[str, object]],
    said: str,
) -> None:
    async with running(tmp_path, monkeypatch) as enzo:
        enzo.github.exchange_error = answer
        started = await enzo.start()
        page = await enzo.approve(started)
        assert page.status_code == 400
        done = await enzo.status(started)
        assert done["status"] == "failed"
        assert said in done["message"]
        assert SECRET not in done["message"] + page.text
        assert (await enzo.row())["connected"] is False


async def test_github_out_of_reach_says_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async with running(tmp_path, monkeypatch) as enzo:
        started = await enzo.start()
        back = enzo.github.consent(await enzo.github_page(started))

        def gone(_request: httpx2.Request) -> httpx2.Response:
            msg = f"no route, {SECRET}"
            raise httpx2.ConnectError(msg)

        async with httpx2.AsyncClient(transport=httpx2.MockTransport(gone)) as http:
            enzo.sign_in._http = http
            page = await enzo.c.get(CALLBACK, params=back)
        assert "Could not reach GitHub" in page.text
        assert SECRET not in page.text


async def test_too_many_sign_ins_at_once_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with running(tmp_path, monkeypatch) as enzo:
        for _ in range(MAX_ATTEMPTS):
            await enzo.start()
        assert (await enzo.c.post(SIGN_IN, json={"browser": True})).status_code == 429


# ---------- staying signed in ----------


async def test_renewing_sends_the_secret_only_for_a_one_click_sign_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with running(tmp_path, monkeypatch) as enzo:
        await enzo.approve(await enzo.start())
        first = await enzo.sign_in.access_token()
        for _ in range(2):  # the renewed one is renewed the same way
            enzo.now[0] += timedelta(hours=8)
            assert await enzo.sign_in.access_token() != first
        assert [form["client_secret"] for form in refresh_requests(enzo.github)] == [SECRET] * 2

        enzo.github.requests.clear()
        started = (await enzo.c.post(SIGN_IN)).json()  # now with a code
        enzo.github.approve_latest()
        enzo.clock.advance(5)
        assert (await enzo.status(started))["status"] == "connected"
        enzo.now[0] += timedelta(hours=8)
        await enzo.sign_in.access_token()
        assert ["client_secret" in form for form in refresh_requests(enzo.github)] == [False]


async def test_a_sign_in_saved_before_this_version_renews_as_before(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with running(tmp_path, monkeypatch) as enzo:
        started = (await enzo.c.post(SIGN_IN)).json()
        enzo.github.approve_latest()
        enzo.clock.advance(5)
        await enzo.status(started)
        saved = enzo.sign_in.credential()
        assert saved is not None
        kept = json.loads(saved.secret_json())
        assert "flow" not in kept  # exactly what 0.4.1 wrote, and can read back
        assert GitHubCredential.model_validate(kept) == saved
        enzo.now[0] += timedelta(hours=8)
        await enzo.sign_in.access_token()
        assert enzo.github.refreshes == 1


async def test_a_copy_without_the_secret_keeps_a_sign_in_it_cannot_renew(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with running(tmp_path, monkeypatch) as enzo:
        await enzo.approve(await enzo.start())
        github = enzo.github
        token = await enzo.sign_in.access_token()
    async with running(tmp_path, monkeypatch, secret=None, github=github) as clone:
        assert await clone.sign_in.access_token() == token  # it works until it runs out
        clone.now[0] += timedelta(hours=8)
        with pytest.raises(AuthError, match="Run enzo update"):
            await clone.sign_in.access_token()
        checked = (await clone.c.post("/connections/github/check")).json()
        assert checked["ok"] is False
        assert "can't renew your GitHub sign-in" in checked["detail"]
        assert github.refreshes == 0
        assert (await clone.row())["connected"] is True
    async with running(tmp_path, monkeypatch, github=github) as updated:
        updated.now[0] += timedelta(hours=8)
        assert await updated.sign_in.access_token() != token  # nobody had to sign in again
        assert github.refreshes == 1


async def test_a_replaced_secret_never_signs_anyone_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with running(tmp_path, monkeypatch) as enzo:
        await enzo.approve(await enzo.start())
        enzo.github.client_secret = fake_key("the-next-secret")
        enzo.now[0] += timedelta(hours=8)
        with pytest.raises(AuthError) as refused:
            await enzo.sign_in.access_token()
        assert str(refused.value) == SECRET_REFUSED
        assert enzo.sign_in.credential() is not None
        enzo.sign_in._app = replace(OURS, client_secret=SecretStr(fake_key("the-next-secret")))
        await enzo.sign_in.access_token()


async def test_a_sign_in_ended_at_github_is_forgotten(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with running(tmp_path, monkeypatch) as enzo:
        await enzo.approve(await enzo.start())
        enzo.github.revoke_all()
        checked = (await enzo.c.post("/connections/github/check")).json()
        assert checked["ok"] is False
        assert "Sign in again: /login github" in checked["detail"]
        assert (await enzo.row())["connected"] is False


# ---------- signing out ends Enzo's access at GitHub ----------

NO_ANSWER: list[int | Literal["offline"]] = ["offline", 503, 503]


def end_requests(github: FakeGitHubOAuth) -> int:
    return [path for _method, path, _form in github.requests].count(
        f"/applications/{OURS.client_id}/grant"
    )


@pytest.fixture
def no_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("enzo.accounts.revoke.BACKOFF_S", (0.0, 0.0))


@pytest.mark.parametrize("how", ["one click", "a code"])
async def test_signing_out_ends_the_access_at_github(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, how: str
) -> None:
    caplog.set_level(logging.DEBUG)
    async with running(tmp_path, monkeypatch) as enzo:
        if how == "one click":
            await enzo.approve(await enzo.start())
        else:
            started = (await enzo.c.post(SIGN_IN)).json()
            enzo.github.approve_latest()
            enzo.clock.advance(5)
            assert (await enzo.status(started))["status"] == "connected"
        token = await enzo.sign_in.access_token()
        out = await enzo.c.delete("/connections/github")
        assert out.json() == {
            "method": "github",
            "label": "octocat",
            "remote_sign_out": "confirmed",
            "remote_failure": None,
        }
        assert end_requests(enzo.github) == 1
        assert all(grant.revoked for grant in enzo.github.grants)
        assert enzo.sign_in.credential() is None
        for shown in (out.text, caplog.text, str([r.__dict__ for r in caplog.records])):
            assert SECRET not in shown
            assert token not in shown


async def test_a_sign_in_that_ran_out_is_renewed_to_end_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with running(tmp_path, monkeypatch) as enzo:
        await enzo.approve(await enzo.start())
        enzo.now[0] += timedelta(hours=9)
        enzo.github.expire_access_tokens()
        out = (await enzo.c.delete("/connections/github")).json()
        assert (out["remote_sign_out"], enzo.github.refreshes) == ("confirmed", 1)
        assert all(grant.revoked for grant in enzo.github.grants)
        assert (await enzo.row())["connected"] is False


@pytest.mark.parametrize(("ran_out", "answer"), [(False, 404), (False, 422), (True, 404)])
async def test_access_the_user_already_ended_is_said_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ran_out: bool, answer: int
) -> None:
    async with running(tmp_path, monkeypatch) as enzo:
        await enzo.approve(await enzo.start())
        enzo.github.revoke_all()
        enzo.github.end_dead = answer
        if ran_out:
            enzo.now[0] += timedelta(hours=9)
        out = (await enzo.c.delete("/connections/github")).json()
        assert (out["method"], out["remote_sign_out"]) == ("github", "already_ended")
        assert (await enzo.row())["connected"] is False


@pytest.mark.parametrize("ran_out", [False, True])
async def test_github_out_of_reach_still_signs_out_here_and_is_not_called_ended(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_backoff: None, ran_out: bool
) -> None:
    async with running(tmp_path, monkeypatch) as enzo:
        await enzo.approve(await enzo.start())
        if ran_out:
            enzo.now[0] += timedelta(hours=9)
            enzo.github.refresh_status = 503
        enzo.github.end_answers = list(NO_ANSWER)
        out = (await enzo.c.delete("/connections/github")).json()
        assert (out["remote_sign_out"], out["remote_failure"]) == ("not_confirmed", "unavailable")
        assert (await enzo.row())["connected"] is False


async def test_one_lost_answer_is_asked_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_backoff: None
) -> None:
    async with running(tmp_path, monkeypatch) as enzo:
        await enzo.approve(await enzo.start())
        enzo.github.end_answers = ["offline"]
        out = (await enzo.c.delete("/connections/github")).json()
        assert (out["remote_sign_out"], end_requests(enzo.github)) == ("confirmed", 2)


@pytest.mark.parametrize("ran_out", [False, True])
async def test_a_replaced_secret_is_a_refusal_not_an_ended_sign_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ran_out: bool
) -> None:
    async with running(tmp_path, monkeypatch) as enzo:
        await enzo.approve(await enzo.start())
        enzo.github.client_secret = fake_key("the-next-secret")
        if ran_out:
            enzo.now[0] += timedelta(hours=9)
        out = (await enzo.c.delete("/connections/github")).json()
        assert (out["remote_sign_out"], out["remote_failure"]) == ("not_confirmed", "refused")
        assert (await enzo.row())["connected"] is False


async def test_a_limit_at_github_is_not_an_ended_sign_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with running(tmp_path, monkeypatch) as enzo:
        await enzo.approve(await enzo.start())
        enzo.github.end_answers = [403]
        enzo.github.user_status = 403
        out = (await enzo.c.delete("/connections/github")).json()
        assert (out["remote_sign_out"], out["remote_failure"]) == ("not_confirmed", "refused")


async def test_without_the_secret_enzo_says_it_had_no_way_to_ask(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with running(tmp_path, monkeypatch) as enzo:
        await enzo.approve(await enzo.start())
        github = enzo.github
    async with running(tmp_path, monkeypatch, secret=None, github=github) as clone:
        out = (await clone.c.delete("/connections/github")).json()
        assert (out["remote_sign_out"], out["remote_failure"]) == ("not_confirmed", None)
        assert end_requests(github) == 0
        assert (await clone.row())["connected"] is False


async def test_a_sign_in_begun_while_github_ends_the_old_one_is_cancelled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """GitHub ends every token of the app, a brand new one too: it must not look connected."""
    async with running(tmp_path, monkeypatch) as enzo:
        await enzo.approve(await enzo.start())
        asked, answer = asyncio.Event(), asyncio.Event()
        send = enzo.sign_in._http.request

        async def slow(method: str, url: str, **kwargs: Any) -> httpx2.Response:
            if method == "DELETE":
                asked.set()
                await answer.wait()
            return await send(method, url, **kwargs)

        monkeypatch.setattr(enzo.sign_in._http, "request", slow)
        leaving = asyncio.create_task(enzo.c.delete("/connections/github"))
        await asyncio.wait_for(asked.wait(), 5)
        started = await enzo.start()
        back = enzo.github.consent(await enzo.github_page(started))
        answer.set()
        assert (await leaving).json()["remote_sign_out"] == "confirmed"
        assert (await enzo.c.get(CALLBACK, params=back)).status_code == 400
        assert (await enzo.row())["connected"] is False
