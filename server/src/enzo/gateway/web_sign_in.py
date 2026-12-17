"""Signing the web app in with a one-time code (ADR 0097).

A page cannot be trusted with the token in its HTML, since any program can fetch the HTML.
``enzo web`` asks for a code with the token, and the browser trades it for the cookie.
"""

import secrets
import time
from collections.abc import Callable

from fastapi import APIRouter, params
from fastapi.responses import PlainTextResponse, RedirectResponse, Response
from pydantic import BaseModel

#: How long the browser keeps the sign-in (the most browsers allow).
COOKIE_DAYS = 400
COOKIE = "enzo_token"
CODE_TTL_S = 60.0


class WebCode(BaseModel):
    code: str


def web_sign_in_routes(
    auth: params.Depends, token: str, clock: Callable[[], float] = time.monotonic
) -> APIRouter:
    """``clock`` is a parameter so a test can move time without waiting."""
    router = APIRouter(prefix="/auth")
    codes: dict[str, float] = {}  # code -> when it stops working; in memory only

    @router.post("/web-code", dependencies=[auth])
    def web_code() -> WebCode:
        now = clock()
        for old in [c for c, until in codes.items() if until <= now]:
            del codes[old]
        code = secrets.token_urlsafe(32)
        codes[code] = now + CODE_TTL_S
        return WebCode(code=code)

    @router.get("/web")
    def web(code: str = "") -> Response:
        match = next((c for c in codes if secrets.compare_digest(c.encode(), code.encode())), None)
        if match is None or codes.pop(match) <= clock():  # single use, even when expired
            return PlainTextResponse(
                "This link has expired. Run `enzo web` again.", status_code=401
            )
        reply = RedirectResponse("/", status_code=303)
        # Kept past a browser restart, so an installed web app opens signed in; browsers cap it at
        # about 400 days, after which `enzo web` signs in again.
        reply.set_cookie(
            COOKIE, token, max_age=COOKIE_DAYS * 86400, httponly=True, samesite="strict", path="/"
        )
        return reply

    return router
