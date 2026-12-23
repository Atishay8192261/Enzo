"""Changing your mind while a sign-in waits (web Cancel, Esc in a terminal): it ends in Enzo too, so
a browser tab left open can no longer connect the account. And Enzo restarting in the middle."""

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, NamedTuple

import httpx2
import pytest
from fastapi import FastAPI

from enzo.store.repository import Store
from tests.connectors.fake_google import CLIENT_FILE
from tests.connectors.test_connector_life import Service, ask, connect
from tests.connectors.test_custom import app_with, connectors
from tests.connectors.test_sign_in import body, consent, held
from tests.gateway.test_api import service
from tests.gateway.test_chatgpt_sign_in import plan_app
from tests.gateway.test_google_sign_in import google_app

type Back = Callable[[str], dict[str, str]]
type Opened = tuple[FastAPI, Any, Back]


def chatgpt(database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Opened:
    app, fake, _ = plan_app(database_url, tmp_path, monkeypatch)
    return app, app.state.accounts.chatgpt, fake.browser


def google(database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Opened:
    app, fake, accounts = google_app(database_url, tmp_path, monkeypatch)
    return app, accounts.google, fake.consent


class Account(NamedTuple):
    name: str
    opened: Callable[..., Opened]
    #: Enzo's own addresses: starting and asking, going to the service, coming back.
    where: str
    go: str
    callback: str


CHATGPT = Account(
    "ChatGPT", chatgpt, "/connections/openai/chatgpt", "/auth/chatgpt", "/auth/callback"
)
GOOGLE = Account(
    "Google", google, "/connections/google/sign-in", "/auth/google", "/auth/google/callback"
)


@pytest.mark.parametrize("account", [CHATGPT, GOOGLE], ids=lambda a: a.name)
@pytest.mark.parametrize("finishing", [False, True])
async def test_a_cancelled_account_sign_in_never_connects(
    database_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    account: Account,
    *,
    finishing: bool,
) -> None:
    """``finishing``: the browser is already back and Enzo is fetching the tokens."""
    app, sign_in, back = account.opened(database_url, tmp_path, monkeypatch)
    async with (
        app.router.lifespan_context(app),
        httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url="http://enzo") as c,
    ):
        if account is GOOGLE:
            await c.put("/connections/google/client", json={"client": CLIENT_FILE})
        login = (await c.post(account.where)).json()["login_id"]
        params = back((await c.get(f"{account.go}/{login}")).headers["location"])

        async def cancel() -> None:
            out = await c.delete(f"{account.where}/{login}")
            assert out.status_code == 200, out.text
            assert out.json()["status"] == "failed"
            assert out.json()["message"] == (
                f"The {account.name} sign-in was cancelled, so nothing was connected."
            )

        if finishing:
            exchange: Callable[..., Awaitable[Any]] = sign_in._exchange

            async def slowly(*args: Any) -> Any:
                got = await exchange(*args)
                await cancel()
                return got

            monkeypatch.setattr(sign_in, "_exchange", slowly)
        else:
            await cancel()
        page = await c.get(account.callback, params=params)
        assert page.status_code == 400
        rows = (await c.get("/connections")).json()
        assert not any(r["connected"] for r in rows if r["provider"] in {"openai", "google"})
        assert (await c.get(f"{account.where}/{login}")).json()["status"] == "failed"
        assert (await c.delete(f"{account.where}/nope")).status_code == 404


async def test_a_cancelled_connector_sign_in_never_connects(store: Store, tmp_path: Path) -> None:
    there, custom = Service(), connectors(tmp_path)
    async with there.up() as url, app_with(service(store, {}), custom) as c:
        started = (await c.post("/connectors/sign-in", json=body(url))).json()
        where = f"/connectors/sign-in/{started['login_id']}"
        out = await c.delete(where)
        assert (out.status_code, out.json()["status"]) == (200, "failed")
        assert out.json()["message"] == "The sign-in was cancelled, so nothing was connected."
        assert (await c.get(where)).json()["status"] == "failed"
        # The tab is still open: its link and its way back lead nowhere now.
        go = await c.get(f"/auth/mcp/{started['login_id']}")
        assert "expired" in go.text
        assert there.oauth.access == set()
        # A new one works at once.
        await connect(c, url)
        assert await ask(custom) == "pasta: Buy basil."

        # Signed in, its tools shown, then "Cancel": the tokens go too.
        await c.delete("/connectors/notes")
        started = (await c.post("/connectors/sign-in", json=body(url))).json()
        await consent(c, started)
        await c.delete(f"/connectors/sign-in/{started['login_id']}")
        assert custom.sign_ins.attempt(started["login_id"]) is None
        assert (await c.delete("/connectors/sign-in/nope")).status_code == 404


async def test_cancelling_a_new_sign_in_keeps_the_one_you_have(
    store: Store, tmp_path: Path
) -> None:
    there, custom = Service(), connectors(tmp_path)
    async with there.up() as url, app_with(service(store, {}), custom) as c:
        await connect(c, url)
        before = held(custom)
        started = (await c.post("/connectors/notes/sign-in")).json()
        await c.delete(f"/connectors/sign-in/{started['login_id']}")
        assert held(custom) == before
        assert await ask(custom) == "pasta: Buy basil."


async def test_enzo_restarting_during_a_sign_in_connects_nothing_and_says_start_again(
    store: Store, tmp_path: Path
) -> None:
    """Case B7: the tab is open at the service while Enzo restarts, then the person allows it."""
    there, custom = Service(), connectors(tmp_path)
    async with there.up() as url:
        async with app_with(service(store, {}), custom) as c:
            started = (await c.post("/connectors/sign-in", json=body(url))).json()
            away = (await c.get(f"/auth/mcp/{started['login_id']}")).headers["location"]
        await asyncio.wait_for(custom.close(), 5)  # it does not wait for the browser
        async with app_with(service(store, {}), connectors(tmp_path)) as c:
            async with httpx2.AsyncClient() as browser:
                there_page = await browser.get(away)
            params = dict(httpx2.URL(there_page.headers["location"]).params)
            page = await c.get("/auth/mcp/callback", params=params)
            assert page.status_code == 400
            assert "Start again from Enzo" in page.text
            gone = await c.get(f"/connectors/sign-in/{started['login_id']}")
            assert (gone.status_code, "start again" in gone.text) == (404, True)
            assert (await c.get("/connectors")).json() == []
        assert there.oauth.access == set()
