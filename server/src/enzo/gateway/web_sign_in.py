"""Signing the web app in with a one-time code (ADR 0097).

A page cannot be trusted with the token in its HTML, since any program can fetch the HTML.
``enzo web`` asks for a code with the token, and the browser trades it for a session cookie.

The cookie never holds the gateway token (ADR 0097 decision 7): browsers send cookies for
``127.0.0.1`` to every port on it, so whatever else listens there would get it. It holds a
random session secret instead, which only opens the web app, ends after 30 days without use,
and can be ended on its own.
"""

import contextlib
import hashlib
import hmac
import json
import math
import secrets
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Cookie, params
from fastapi.responses import PlainTextResponse, RedirectResponse, Response
from pydantic import BaseModel

from enzo.accounts.vault import write_private

COOKIE = "enzo_session"
#: The cookie older versions set: it held the token itself, so a sign-in deletes it.
OLD_COOKIE = "enzo_token"
#: A session ends after this long without use; each use past half of it starts it again.
SESSION_DAYS = 30
SESSION_S = SESSION_DAYS * 86400.0
#: Browsers signed in at once; the one that would end first goes when another signs in.
MOST_SESSIONS = 20
CODE_TTL_S = 60.0


class WebCode(BaseModel):
    code: str


class WebSessions:
    """The web app's signed-in browsers: each one a secret its cookie holds.

    Only a keyed hash of each secret is kept, so the file alone signs nobody in. The key is the
    gateway token: a new token ends every session.
    """

    def __init__(
        self, token: str, path: Path | None = None, clock: Callable[[], float] = time.time
    ) -> None:
        """``path`` keeps sessions across restarts (an installed gateway); None keeps them in
        memory. ``clock`` is wall time, since the end of a session outlives the process."""
        self._key = token.encode()
        self._path = path
        self._clock = clock
        self._lock = threading.Lock()
        self._until: dict[str, float] = self._load()

    def start(self) -> str:
        secret = secrets.token_urlsafe(32)
        with self._lock:
            now = self._clock()
            self._drop_ended(now)
            while len(self._until) >= MOST_SESSIONS:
                del self._until[min(self._until, key=self._until.__getitem__)]
            self._until[self._digest(secret)] = now + SESSION_S
            self._save()
        return secret

    def check(self, secret: str | None) -> Literal["no", "yes", "renewed"]:
        """Whether the secret is a session that has not ended. Past half its life, a use starts it
        again ("renewed"): the caller then sends the cookie again, so the browser keeps it too."""
        if not secret:
            return "no"
        digest = self._digest(secret)
        with self._lock:
            now = self._clock()
            until = self._until.get(digest)
            if until is None or until <= now:
                if until is not None:
                    del self._until[digest]
                    self._save()
                return "no"
            if until - now >= SESSION_S / 2:
                return "yes"
            self._until[digest] = now + SESSION_S
            self._save()
            return "renewed"

    def end(self, secret: str | None) -> None:
        if not secret:
            return
        with self._lock:
            if self._until.pop(self._digest(secret), None) is not None:
                self._save()

    def end_all(self) -> int:
        with self._lock:
            ended = len(self._until)
            self._until.clear()
            self._save()
        return ended

    def _digest(self, secret: str) -> str:
        return hmac.new(self._key, secret.encode(), hashlib.sha256).hexdigest()

    def _drop_ended(self, now: float) -> None:
        for digest in [d for d, until in self._until.items() if until <= now]:
            del self._until[digest]

    def _load(self) -> dict[str, float]:
        if self._path is None:
            return {}
        with contextlib.suppress(OSError, ValueError):
            kept = json.loads(self._path.read_text(encoding="utf-8"))
            if isinstance(kept, dict):
                return {
                    d: float(u)
                    for d, u in kept.items()
                    if isinstance(d, str)
                    and isinstance(u, int | float)
                    and not isinstance(u, bool)
                    and math.isfinite(u)
                }
        return {}  # missing or unreadable: everyone signs in again, nobody is let in

    def _save(self) -> None:
        if self._path is not None:
            write_private(self._path, json.dumps(self._until))


def set_session_cookie(response: Response, secret: str) -> None:
    response.set_cookie(
        COOKIE, secret, max_age=int(SESSION_S), httponly=True, samesite="strict", path="/"
    )


def web_sign_in_routes(
    auth: params.Depends, sessions: WebSessions, clock: Callable[[], float] = time.monotonic
) -> APIRouter:
    """``clock`` times the one-time codes; it is a parameter so a test can move time."""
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
        set_session_cookie(reply, sessions.start())
        reply.delete_cookie(OLD_COOKIE, path="/", httponly=True, samesite="strict")
        return reply

    @router.post("/sign-out", status_code=204)
    def sign_out(enzo_session: str | None = Cookie(default=None)) -> Response:
        """Ends this browser's session. Open: it can only end the session its own cookie holds."""
        sessions.end(enzo_session)
        reply = Response(status_code=204)
        reply.delete_cookie(COOKIE, path="/", httponly=True, samesite="strict")
        return reply

    @router.delete("/web-sessions", dependencies=[auth])
    def end_web_sessions() -> dict[str, int]:
        """Signs every browser out, for when one was lost or the cookie may have leaked."""
        return {"ended": sessions.end_all()}

    return router
