"""Signing the web app in with a one-time code (ADR 0097)."""

import stat
from pathlib import Path

import httpx2
from fastapi import Depends, FastAPI, Header, HTTPException

from enzo.gateway.web_sign_in import (
    CODE_TTL_S,
    MOST_SESSIONS,
    OLD_COOKIE,
    SEEN_SAVE_S,
    SESSION_S,
    WebSessions,
    cookie_name,
    device,
    web_sign_in_routes,
)
from tests.fakes import fake_key

TOKEN = fake_key("web")
COOKIE = cookie_name(8787)


def app_at(now: list[float], sessions: WebSessions | None = None) -> httpx2.AsyncClient:
    def authorized(authorization: str | None = Header(default=None)) -> None:
        if authorization != f"Bearer {TOKEN}":
            raise HTTPException(401)

    app = FastAPI()
    kept = sessions or WebSessions(TOKEN, clock=lambda: now[0])
    app.include_router(web_sign_in_routes(Depends(authorized), kept, 8787, clock=lambda: now[0]))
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


MAC_CHROME = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
IPHONE_SAFARI = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1"
)


def test_a_browser_is_named_from_a_short_list_never_its_raw_user_agent() -> None:
    assert device(MAC_CHROME) == ("Chrome", "macOS")
    assert device(IPHONE_SAFARI) == ("Safari", "iOS")
    edge = "Mozilla/5.0 (Windows NT 10.0) Chrome/131.0 Safari/537.36 Edg/131.0"
    assert device(edge) == ("Edge", "Windows")
    assert device("<script>") == device(None) == ("Unknown browser", "Unknown system")


async def test_the_signed_in_browsers_are_listed_with_this_one_marked() -> None:
    now = [1_000.0]
    sessions = WebSessions(TOKEN, clock=lambda: now[0])
    phone = sessions.start(IPHONE_SAFARI)
    now[0] = 2_000.0
    laptop = sessions.start(MAC_CHROME)
    now[0] = 3_000.0
    assert sessions.check(phone) == "yes"
    async with app_at(now, sessions) as c:
        assert (await c.get("/auth/web-sessions")).status_code == 401
        listed = (
            await c.get("/auth/web-sessions", headers={**BEARER, "Cookie": f"{COOKIE}={laptop}"})
        ).json()
    assert [(x["browser"], x["os"], x["this_browser"]) for x in listed] == [
        ("Chrome", "macOS", True),
        ("Safari", "iOS", False),
    ]
    assert listed[1]["started_at"].startswith("1970-01-01T00:16:40")
    assert listed[1]["last_seen_at"].startswith("1970-01-01T00:50:00")
    text = str(listed)
    assert phone not in text  # an id never is, or leads to, a secret
    assert laptop not in text
    assert "Mozilla" not in text


async def test_one_browser_can_be_ended_by_its_id() -> None:
    sessions = WebSessions(TOKEN, clock=lambda: 0.0)
    mine, lost = sessions.start(MAC_CHROME), sessions.start(IPHONE_SAFARI)
    me = {**BEARER, "Cookie": f"{COOKIE}={mine}"}
    async with app_at([0.0], sessions) as c:
        listed = (await c.get("/auth/web-sessions", headers=me)).json()
        lost_id = next(x["id"] for x in listed if not x["this_browser"])
        mine_id = next(x["id"] for x in listed if x["this_browser"])
        assert (await c.delete(f"/auth/web-sessions/{lost_id}")).status_code == 401
        reply = await c.delete(f"/auth/web-sessions/{lost_id}", headers=me)
        assert reply.status_code == 204
        assert "set-cookie" not in reply.headers  # this browser stays signed in
        assert (await c.delete(f"/auth/web-sessions/{lost_id}", headers=me)).status_code == 404
        assert sessions.check(lost) == "no"
        assert sessions.check(mine) == "yes"
        own = await c.delete(f"/auth/web-sessions/{mine_id}", headers=me)
        assert own.status_code == 204
        assert "max-age=0" in _cookie(own, COOKIE).lower()  # ending this one signs it out
    assert sessions.check(mine) == "no"


async def test_every_other_browser_can_be_ended_keeping_this_one() -> None:
    sessions = WebSessions(TOKEN, clock=lambda: 0.0)
    mine = sessions.start(MAC_CHROME)
    others = [sessions.start(IPHONE_SAFARI) for _ in range(3)]
    async with app_at([0.0], sessions) as c:
        reply = await c.delete(
            "/auth/web-sessions",
            params={"keep_this": "true"},
            headers={**BEARER, "Cookie": f"{COOKIE}={mine}"},
        )
        assert reply.json() == {"ended": 3}
    assert sessions.check(mine) == "yes"
    assert all(sessions.check(s) == "no" for s in others)


def test_last_seen_is_saved_now_and_then_not_on_every_request(tmp_path: Path) -> None:
    path = tmp_path / "web-sessions.json"
    now = [0.0]
    sessions = WebSessions(TOKEN, path, clock=lambda: now[0])
    secret = sessions.start(MAC_CHROME)
    now[0] = 60.0
    sessions.check(secret)
    before = path.read_text(encoding="utf-8")
    assert '"seen": 0.0' in before  # a minute later: not written again
    now[0] = SEEN_SAVE_S + 1
    sessions.check(secret)
    after = WebSessions(TOKEN, path, clock=lambda: now[0]).listed(secret)
    assert after[0].last_seen_at.timestamp() == SEEN_SAVE_S + 1
    assert after[0].browser == "Chrome"


def test_a_sessions_file_from_before_the_list_still_signs_in(tmp_path: Path) -> None:
    """Older versions kept only each session's end time: their browsers stay signed in."""
    path = tmp_path / "web-sessions.json"
    old = WebSessions(TOKEN, None, clock=lambda: 0.0)
    secret = old.start()
    digest = old._digest(secret)
    path.write_text(f'{{"{digest}": {SESSION_S}}}', encoding="utf-8")
    sessions = WebSessions(TOKEN, path, clock=lambda: 1.0)
    assert sessions.check(secret) == "yes"
    (listed,) = sessions.listed(secret)
    assert listed.this_browser
    assert listed.browser == "Unknown browser"
