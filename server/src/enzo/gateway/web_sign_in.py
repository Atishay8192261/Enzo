"""Signing the web app in with a one-time code (ADR 0097).

A page cannot be trusted with the token in its HTML, since any program can fetch the HTML.
``enzo web`` asks for a code with the token, and the browser trades it for a session cookie.

The cookie never holds the gateway token (ADR 0097 decision 7): browsers send cookies for
``127.0.0.1`` to every port on it, so whatever else listens there would get it. It holds a
random session secret instead, which only opens the web app, ends after 30 days without use,
and can be ended on its own.

For the same reason the cookie's name carries the port (#434): with one name on every port, two
Enzos on one computer would each replace the other's cookie and sign the browser out of it. A
cookie set before that, under the bare name, still opens the Enzo that set it, which then moves
it to the new name.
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
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Header, HTTPException, Request, params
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
#: "Last seen" is written at most this often, so a busy browser does not rewrite the file on
#: every request: the list shows it to within about ten minutes.
SEEN_SAVE_S = 600.0


class WebCode(BaseModel):
    code: str


class WebSessionOut(BaseModel):
    """A signed-in browser as Settings lists it. No address, no raw user agent."""

    id: str
    browser: str
    os: str
    started_at: datetime
    last_seen_at: datetime
    this_browser: bool


@dataclass(slots=True)
class _Session:
    until: float
    #: Opaque and random: it names the session without being, or leading to, its secret.
    id: str
    started: float
    seen: float
    browser: str = "Unknown browser"
    os: str = "Unknown system"
    saved_seen: float = 0.0


#: Checked in order: Edge and Opera say "Chrome" too, and Chrome says "Safari".
_BROWSERS = (
    ("Edg/", "Edge"),
    ("OPR/", "Opera"),
    ("Firefox/", "Firefox"),
    ("FxiOS/", "Firefox"),
    ("CriOS/", "Chrome"),
    ("Chrome/", "Chrome"),
    ("Safari/", "Safari"),
)
_SYSTEMS = (
    ("iPhone", "iOS"),
    ("iPad", "iPadOS"),
    ("Android", "Android"),
    ("CrOS", "ChromeOS"),
    ("Mac OS X", "macOS"),
    ("Macintosh", "macOS"),
    ("Windows", "Windows"),
    ("Linux", "Linux"),
)


def device(user_agent: str | None) -> tuple[str, str]:
    """The browser and system a user agent names, from a short fixed list: never the raw string,
    which a page could have chosen and which fingerprints the browser."""
    ua = user_agent or ""
    browser = next((name for mark, name in _BROWSERS if mark in ua), "Unknown browser")
    system = next((name for mark, name in _SYSTEMS if mark in ua), "Unknown system")
    return browser, system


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
        self._until: dict[str, _Session] = self._load()

    def start(self, user_agent: str | None = None) -> str:
        secret = secrets.token_urlsafe(32)
        browser, system = device(user_agent)
        with self._lock:
            now = self._clock()
            self._drop_ended(now)
            while len(self._until) >= MOST_SESSIONS:
                del self._until[min(self._until, key=lambda d: self._until[d].until)]
            self._until[self._digest(secret)] = _Session(
                until=now + SESSION_S,
                id=secrets.token_hex(8),
                started=now,
                seen=now,
                browser=browser,
                os=system,
                saved_seen=now,
            )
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
            session = self._until.get(digest)
            if session is None or session.until <= now:
                if session is not None:
                    del self._until[digest]
                    self._save()
                return "no"
            session.seen = now
            if session.until - now >= SESSION_S / 2:
                if now - session.saved_seen >= SEEN_SAVE_S:
                    self._save()
                return "yes"
            session.until = now + SESSION_S
            self._save()
            return "renewed"

    def listed(self, secret: str | None) -> list[WebSessionOut]:
        """The browsers signed in now, the one that started last first; ``secret`` marks this
        browser's own."""
        mine = self._digest(secret) if secret else None
        with self._lock:
            now = self._clock()
            alive = [(d, x) for d, x in self._until.items() if x.until > now]
        alive.sort(key=lambda pair: pair[1].started, reverse=True)
        return [
            WebSessionOut(
                id=x.id,
                browser=x.browser,
                os=x.os,
                started_at=_when(x.started),
                last_seen_at=_when(x.seen),
                this_browser=d == mine,
            )
            for d, x in alive
        ]

    def end_id(self, session_id: str) -> bool:
        """Ends the browser with that listed id; False when there is none."""
        with self._lock:
            digest = next(
                (d for d, x in self._until.items() if secrets.compare_digest(x.id, session_id)),
                None,
            )
            if digest is None:
                return False
            del self._until[digest]
            self._save()
            return True

    def is_this(self, session_id: str, secret: str | None) -> bool:
        if not secret:
            return False
        with self._lock:
            session = self._until.get(self._digest(secret))
            return session is not None and secrets.compare_digest(session.id, session_id)

    def end_others(self, secret: str | None) -> int:
        """Ends every browser but the one ``secret`` signs in; all of them without it."""
        keep = self._digest(secret) if secret else None
        with self._lock:
            others = [d for d in self._until if d != keep]
            for digest in others:
                del self._until[digest]
            self._save()
        return len(others)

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
        for digest in [d for d, x in self._until.items() if x.until <= now]:
            del self._until[digest]

    def _load(self) -> dict[str, _Session]:
        if self._path is None:
            return {}
        with contextlib.suppress(OSError, ValueError):
            kept = json.loads(self._path.read_text(encoding="utf-8"))
            if isinstance(kept, dict):
                loaded = {d: _read(x) for d, x in kept.items() if isinstance(d, str)}
                return {d: x for d, x in loaded.items() if x is not None}
        return {}  # missing or unreadable: everyone signs in again, nobody is let in

    def _save(self) -> None:
        if self._path is not None:
            for session in self._until.values():
                session.saved_seen = session.seen
            kept = {
                d: {k: v for k, v in asdict(x).items() if k != "saved_seen"}
                for d, x in self._until.items()
            }
            write_private(self._path, json.dumps(kept))


def _number(value: object) -> float | None:
    if isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value):
        return float(value)
    return None


def _text(value: object, default: str) -> str:
    return value[:40] if isinstance(value, str) and value else default


def _read(kept: object) -> _Session | None:
    """One saved session; a file from before the list (a bare end time) still loads."""
    until = _number(kept)
    if until is not None:
        start = until - SESSION_S
        return _Session(until=until, id=secrets.token_hex(8), started=start, seen=start)
    if not isinstance(kept, dict):
        return None
    until = _number(kept.get("until"))
    if until is None:
        return None
    started = _number(kept.get("started"))
    started = until - SESSION_S if started is None else started
    seen = _number(kept.get("seen"))
    seen = started if seen is None else seen
    session_id = kept.get("id")
    return _Session(
        until=until,
        id=session_id if isinstance(session_id, str) and session_id else secrets.token_hex(8),
        started=started,
        seen=seen,
        browser=_text(kept.get("browser"), "Unknown browser"),
        os=_text(kept.get("os"), "Unknown system"),
        saved_seen=seen,
    )


def _when(at: float) -> datetime:
    return datetime.fromtimestamp(at, UTC)


def cookie_name(port: int) -> str:
    """The session cookie of the Enzo on ``port``: ``enzo_session_8787``."""
    return f"{COOKIE}_{port}"


def session_secret(request: Request, port: int) -> tuple[str | None, bool]:
    """The session secret this browser sent, and whether it came under the bare name an Enzo
    before #434 set (to be moved to the new name once it proves to be this Enzo's)."""
    secret = request.cookies.get(cookie_name(port))
    if secret is not None:
        return secret, False
    old = request.cookies.get(COOKIE)
    return old, old is not None


def set_session_cookie(response: Response, secret: str, port: int) -> None:
    response.set_cookie(
        cookie_name(port),
        secret,
        max_age=int(SESSION_S),
        httponly=True,
        samesite="strict",
        path="/",
    )


def session_opens(request: Request, response: Response, sessions: WebSessions, port: int) -> bool:
    """Whether this browser's session cookie opens this Enzo. The browser keeps the cookie as long
    as the session lasts; one under the bare name that opens it is this Enzo's, so it moves to
    the name with the port."""
    secret, bare = session_secret(request, port)
    seen = sessions.check(secret)
    if secret is None or seen == "no":
        return False
    if seen == "renewed" or bare:
        set_session_cookie(response, secret, port)
    if bare:
        response.delete_cookie(COOKIE, path="/", httponly=True, samesite="strict")
    return True


def forget_session_cookie(response: Response, port: int, *, bare: bool = False) -> None:
    """Deletes this Enzo's cookie and, with ``bare``, the one under the name before #434 (only
    when that one was this Enzo's: another Enzo may still be using it)."""
    response.delete_cookie(cookie_name(port), path="/", httponly=True, samesite="strict")
    if bare:
        response.delete_cookie(COOKIE, path="/", httponly=True, samesite="strict")


def web_sign_in_routes(
    auth: params.Depends,
    sessions: WebSessions,
    port: int,
    clock: Callable[[], float] = time.monotonic,
) -> APIRouter:
    """``port``: the gateway's, which names its cookie. ``clock`` times the one-time codes; it is
    a parameter so a test can move time."""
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
    def web(code: str = "", user_agent: str | None = Header(default=None)) -> Response:
        match = next((c for c in codes if secrets.compare_digest(c.encode(), code.encode())), None)
        if match is None or codes.pop(match) <= clock():  # single use, even when expired
            return PlainTextResponse(
                "This link has expired. Run `enzo web` again.", status_code=401
            )
        reply = RedirectResponse("/", status_code=303)
        set_session_cookie(reply, sessions.start(user_agent), port)
        reply.delete_cookie(OLD_COOKIE, path="/", httponly=True, samesite="strict")
        return reply

    @router.post("/sign-out", status_code=204)
    def sign_out(request: Request) -> Response:
        """Ends this browser's session. Open: it can only end the session its own cookie holds."""
        secret, bare = session_secret(request, port)
        mine = bare and sessions.check(secret) != "no"
        sessions.end(secret)
        reply = Response(status_code=204)
        forget_session_cookie(reply, port, bare=mine)
        return reply

    @router.get("/web-sessions", dependencies=[auth])
    def web_sessions(request: Request) -> list[WebSessionOut]:
        """The browsers signed in to the web app, so a lost or unknown one can be ended."""
        return sessions.listed(session_secret(request, port)[0])

    @router.delete("/web-sessions/{session_id}", status_code=204, dependencies=[auth])
    def end_web_session(session_id: str, request: Request) -> Response:
        """Ends one browser's session; ending this browser's own signs it out."""
        secret, bare = session_secret(request, port)
        this = sessions.is_this(session_id, secret)
        if not sessions.end_id(session_id):
            raise HTTPException(404, "no browser is signed in with that id")
        reply = Response(status_code=204)
        if this:
            forget_session_cookie(reply, port, bare=bare)
        return reply

    @router.delete("/web-sessions", dependencies=[auth])
    def end_web_sessions(request: Request, keep_this: bool = False) -> dict[str, int]:
        """Signs every browser out, for when one was lost or the cookie may have leaked; with
        ``keep_this``, every browser but the one asking."""
        if keep_this:
            return {"ended": sessions.end_others(session_secret(request, port)[0])}
        return {"ended": sessions.end_all()}

    return router
