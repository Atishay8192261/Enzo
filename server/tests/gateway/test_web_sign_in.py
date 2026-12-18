"""Signing the web app in with a one-time code (ADR 0097)."""

import stat
from pathlib import Path

import httpx2
from fastapi import Depends, FastAPI, Header, HTTPException

from enzo.gateway.web_sign_in import (
    CODE_TTL_S,
    COOKIE,
    MOST_SESSIONS,
    OLD_COOKIE,
    SESSION_S,
    WebSessions,
    web_sign_in_routes,
)
from tests.fakes import fake_key

TOKEN = fake_key("web")


def app_at(now: list[float], sessions: WebSessions | None = None) -> httpx2.AsyncClient:
    def authorized(authorization: str | None = Header(default=None)) -> None:
        if authorization != f"Bearer {TOKEN}":
            raise HTTPException(401)

    app = FastAPI()
    kept = sessions or WebSessions(TOKEN, clock=lambda: now[0])
    app.include_router(web_sign_in_routes(Depends(authorized), kept, clock=lambda: now[0]))
    return httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url="http://enzo")


BEARER = {"Authorization": f"Bearer {TOKEN}"}


def _cookie(reply: httpx2.Response, name: str) -> str:
    return next(c for c in reply.headers.get_list("set-cookie") if c.startswith(f"{name}="))


async def test_a_code_needs_the_token() -> None:
    async with app_at([0.0]) as c:
        assert (await c.post("/auth/web-code")).status_code == 401


async def test_a_code_signs_in_once_with_a_session_that_is_not_the_token() -> None:
    sessions = WebSessions(TOKEN, clock=lambda: 0.0)
    async with app_at([0.0], sessions) as c:
        code = (await c.post("/auth/web-code", headers=BEARER)).json()["code"]
        reply = await c.get("/auth/web", params={"code": code})
        assert reply.status_code == 303
        assert reply.headers["location"] == "/"
        cookie = _cookie(reply, COOKIE)
        secret = cookie.split(";", 1)[0].removeprefix(f"{COOKIE}=")
        assert TOKEN not in reply.headers.get("set-cookie", "")
        assert sessions.check(secret) == "yes"
        assert "HttpOnly" in cookie
        assert "SameSite=strict" in cookie
        assert "Path=/" in cookie
        assert f"max-age={30 * 86400}" in cookie.lower()
        # The cookie older versions set held the token itself: signing in deletes it.
        assert "max-age=0" in _cookie(reply, OLD_COOKIE).lower()
        again = await c.get("/auth/web", params={"code": code})
        assert again.status_code == 401
        assert "set-cookie" not in again.headers


async def test_a_code_expires_after_a_minute() -> None:
    now = [0.0]
    async with app_at(now) as c:
        code = (await c.post("/auth/web-code", headers=BEARER)).json()["code"]
        now[0] = CODE_TTL_S + 1
        assert (await c.get("/auth/web", params={"code": code})).status_code == 401


async def test_a_wrong_or_missing_code_is_refused() -> None:
    async with app_at([0.0]) as c:
        await c.post("/auth/web-code", headers=BEARER)
        assert (await c.get("/auth/web", params={"code": "nope"})).status_code == 401
        assert (await c.get("/auth/web")).status_code == 401


async def test_signing_out_ends_only_this_browser() -> None:
    sessions = WebSessions(TOKEN, clock=lambda: 0.0)
    mine, other = sessions.start(), sessions.start()
    async with app_at([0.0], sessions) as c:
        reply = await c.post("/auth/sign-out", headers={"Cookie": f"{COOKIE}={mine}"})
        assert reply.status_code == 204
        assert "max-age=0" in _cookie(reply, COOKIE).lower()
    assert sessions.check(mine) == "no"
    assert sessions.check(other) == "yes"


async def test_every_browser_can_be_signed_out_with_the_token() -> None:
    sessions = WebSessions(TOKEN, clock=lambda: 0.0)
    first, second = sessions.start(), sessions.start()
    async with app_at([0.0], sessions) as c:
        assert (await c.delete("/auth/web-sessions")).status_code == 401
        reply = await c.delete("/auth/web-sessions", headers=BEARER)
        assert reply.json() == {"ended": 2}
    assert sessions.check(first) == sessions.check(second) == "no"


def test_a_session_ends_after_thirty_days_without_use() -> None:
    now = [0.0]
    sessions = WebSessions(TOKEN, clock=lambda: now[0])
    secret = sessions.start()
    now[0] = SESSION_S / 2 - 1
    assert sessions.check(secret) == "yes"
    now[0] = SESSION_S + 1
    assert sessions.check(secret) == "no"
    assert sessions.check("") == sessions.check(None) == sessions.check("guess") == "no"


def test_a_session_in_use_starts_again_past_half_its_life() -> None:
    now = [0.0]
    sessions = WebSessions(TOKEN, clock=lambda: now[0])
    secret = sessions.start()
    now[0] = SESSION_S * 0.75
    assert sessions.check(secret) == "renewed"
    now[0] = SESSION_S * 1.1  # past the first 30 days, inside the renewed ones
    assert sessions.check(secret) == "yes"


def test_sessions_last_across_restarts_but_not_a_new_token(tmp_path: Path) -> None:
    path = tmp_path / "state" / "web-sessions.json"
    secret = WebSessions(TOKEN, path, clock=lambda: 0.0).start()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert secret not in path.read_text(encoding="utf-8")  # only a keyed hash is kept
    assert WebSessions(TOKEN, path, clock=lambda: 1.0).check(secret) == "yes"
    assert WebSessions(fake_key("new"), path, clock=lambda: 1.0).check(secret) == "no"


def test_an_unreadable_sessions_file_lets_nobody_in(tmp_path: Path) -> None:
    path = tmp_path / "web-sessions.json"
    for text in ("not json", "[1, 2]", '{"a": "soon"}', '{"a": NaN}', '{"a": true}'):
        path.write_text(text, encoding="utf-8")
        sessions = WebSessions(TOKEN, path, clock=lambda: 0.0)
        assert sessions.check("a") == "no"
        assert sessions.start()  # and signing in works again


def test_the_oldest_session_goes_when_too_many_browsers_sign_in() -> None:
    now = [0.0]
    sessions = WebSessions(TOKEN, clock=lambda: now[0])
    first = sessions.start()
    rest = []
    for i in range(MOST_SESSIONS):
        now[0] = float(i + 1)
        rest.append(sessions.start())
    assert sessions.check(first) == "no"
    assert all(sessions.check(s) == "yes" for s in rest)
