"""Signing the web app in with a one-time code (ADR 0097)."""

import httpx2
from fastapi import Depends, FastAPI, Header, HTTPException

from enzo.gateway.web_sign_in import CODE_TTL_S, COOKIE, web_sign_in_routes
from tests.fakes import fake_key

TOKEN = fake_key("web")


def app_at(now: list[float]) -> httpx2.AsyncClient:
    def authorized(authorization: str | None = Header(default=None)) -> None:
        if authorization != f"Bearer {TOKEN}":
            raise HTTPException(401)

    app = FastAPI()
    app.include_router(web_sign_in_routes(Depends(authorized), TOKEN, clock=lambda: now[0]))
    return httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url="http://enzo")


BEARER = {"Authorization": f"Bearer {TOKEN}"}


async def test_a_code_needs_the_token() -> None:
    async with app_at([0.0]) as c:
        assert (await c.post("/auth/web-code")).status_code == 401


async def test_a_code_signs_in_once_and_sets_the_cookie() -> None:
    async with app_at([0.0]) as c:
        code = (await c.post("/auth/web-code", headers=BEARER)).json()["code"]
        reply = await c.get("/auth/web", params={"code": code})
        assert reply.status_code == 303
        assert reply.headers["location"] == "/"
        cookie = reply.headers["set-cookie"]
        assert cookie.startswith(f"{COOKIE}={TOKEN}")
        assert "HttpOnly" in cookie
        assert "SameSite=strict" in cookie
        assert "Path=/" in cookie
        assert f"max-age={400 * 86400}" in cookie.lower()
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
