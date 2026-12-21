"""The hosted demo's front door (ADR 0103): the one public address, in front of each visitor's
own Enzo on 127.0.0.1.

An invite link (``/i/<token>``) sets a cookie; every later request with that cookie goes to that
visitor's Enzo, started on the first one, with its gateway token added. A request without a valid
invite reaches no Enzo. The door also stops the Enzo of an invite that was taken away and deletes
its folders.
"""

import asyncio
import contextlib
import logging
import os
import shutil
import signal
import socket
import sys
import time
from collections.abc import AsyncIterator, Callable, Iterator
from pathlib import Path
from urllib.parse import urlsplit

import httpx2
from starlette.applications import Starlette
from starlette.background import BackgroundTask
from starlette.requests import Request
from starlette.responses import (
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)
from starlette.routing import Route

from enzo.demo import invites
from enzo.demo.invites import Invite
from enzo.gateway.headers import SecurityHeaders
from enzo.gateway.origin import CHANGES

log = logging.getLogger("enzo.demo")

COOKIE = "enzo_demo"
#: How long an invite link keeps a browser signed in to the demo.
COOKIE_DAYS = 30
#: How often taken-away invites, idle visitors and full folders are looked for.
SWEEP_SECONDS = 30
#: Visitors' Enzos running at once (each about 400 MB with its database): more would run the
#: demo machine out of memory and stop every visitor's.
MOST_RUNNING = 12
#: A visitor's Enzo with no request and no open page for this long is stopped (its reminders
#: and panels too, so nothing keeps spending once they leave); their next visit starts it again.
IDLE_SECONDS = 30 * 60
#: Requests one visitor may have open at once (each open page holds one for its updates), so
#: one visitor cannot use up the door for everyone.
MOST_OPEN = 16
#: The largest request body the door passes on (a dropped document or picture fits).
MOST_BODY_BYTES = 32 * 1024 * 1024
#: A visitor's folders may grow to this; past it their Enzo takes no more changes.
MOST_FOLDER_BYTES = 1024 * 1024 * 1024
#: Not passed on: they describe one hop, or would reach the visitor's Enzo as someone else.
DROPPED = frozenset(
    {
        "host",
        "cookie",
        "authorization",
        "origin",
        "referer",
        "connection",
        "keep-alive",
        "transfer-encoding",
        "upgrade",
        "te",
        "trailer",
        "proxy-authorization",
        "proxy-connection",
        # Who the visitor says they are or came through: the Enzo behind trusts 127.0.0.1.
        "forwarded",
        "x-forwarded-for",
        "x-forwarded-host",
        "x-forwarded-proto",
        "x-real-ip",
    }
)
DROPPED_BACK = frozenset({"connection", "keep-alive", "transfer-encoding", "upgrade", "trailer"})

PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>Enzo demo</title>
<meta name="viewport" content="width=device-width, initial-scale=1">{head}</head>
<body style="font-family: system-ui, sans-serif; max-width: 32rem; margin: 4rem auto;
padding: 0 1rem"><h1>Enzo</h1><p>{text}</p></body></html>"""
NO_INVITE = PAGE.format(
    head="",
    text="This demo is by invite. Open the link you were sent, or install Enzo yourself: "
    '<a href="https://github.com/Atishay8192261/Enzo">github.com/Atishay8192261/Enzo</a>.',
)
STARTING = PAGE.format(
    head='<meta http-equiv="refresh" content="3">',
    text="Starting your own Enzo. This page opens it in a few seconds.",
)
FULL = PAGE.format(
    head='<meta http-equiv="refresh" content="60">',
    text="The demo is busy right now. This page tries again in a minute.",
)
#: Asked before an invite link replaces the one this browser already uses: a page on another
#: site could otherwise open someone else's invite here and read what the visitor types.
SWITCH = PAGE.format(
    head="",
    text="This browser already uses another Enzo demo invite. "
    '<form method="post"><button type="submit">Use this invite instead</button></form>',
)


class DemoFullError(Exception):
    """As many visitors' Enzos run as the demo machine holds."""


class TooBigError(Exception):
    """A request body past :data:`MOST_BODY_BYTES`."""


def _port_free(port: int) -> bool:
    """Nothing listens on 127.0.0.1:``port`` (another program there would get the visitor's
    requests and their Enzo's token)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def _size(folder: Path) -> int:
    """The bytes of every file under ``folder`` (links not followed: the shared model)."""
    total = 0
    for top, _dirs, names in os.walk(folder):
        for name in names:
            with contextlib.suppress(OSError):
                total += os.lstat(os.path.join(top, name)).st_size
    return total


class Visitors:
    """Each invited visitor's Enzo: started on their first request, stopped when the invite is
    taken away, when they have been away a while, or when the door closes."""

    def __init__(
        self,
        root: Path,
        here: dict[str, str],
        http: httpx2.AsyncClient,
        *,
        most: int = MOST_RUNNING,
        idle_s: float = IDLE_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._root = root
        self._here = here
        self._http = http
        self._most = most
        self._idle_s = idle_s
        self._clock = clock
        self._running: dict[str, asyncio.subprocess.Process] = {}
        #: One start at a time per visitor: a page's first requests arrive together.
        self._starting: dict[str, asyncio.Lock] = {}
        self._seen: dict[str, float] = {}
        self._open: dict[str, int] = {}
        #: Visitors whose folders grew past :data:`MOST_FOLDER_BYTES`.
        self.full: set[str] = set()

    def _alive(self) -> list[str]:
        return [n for n, p in self._running.items() if p.returncode is None]

    async def ready(self, invite: Invite) -> bool:
        """The visitor's Enzo answers now (started if it was not running). Raises
        :class:`DemoFullError` when it is not running and no more can."""
        self._seen[invite.name] = self._clock()
        async with self._starting.setdefault(invite.name, asyncio.Lock()):
            process = self._running.get(invite.name)
            if process is None or process.returncode is not None:
                if len(self._alive()) >= self._most:
                    raise DemoFullError
                if not _port_free(invite.port):
                    # Its last Enzo is still stopping, or another program took the port.
                    log.warning("demo.port_taken", extra={"visitor": invite.name})
                    return False
                self._running[invite.name] = await self._start(invite)
                log.info("demo.start", extra={"visitor": invite.name})
                return False
        try:
            answer = await self._http.get(f"http://127.0.0.1:{invite.port}/healthz", timeout=2.0)
        except httpx2.HTTPError:
            return False
        return answer.status_code == 200

    async def _start(self, invite: Invite) -> asyncio.subprocess.Process:
        home = invites.folder(self._root, invite.name)
        return await asyncio.create_subprocess_exec(
            sys.executable,
            "-P",  # nothing imported from the folder it starts in
            "-m",
            "enzo.cli",
            "serve",
            "--service",
            env=invites.environment(self._root, invite, self._here),
            cwd=home,
            start_new_session=True,  # its own process group: stopped whole
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )

    @contextlib.contextmanager
    def opened(self, name: str) -> Iterator[bool]:
        """Counts a request the visitor has open; yields False when they have too many."""
        if self._open.get(name, 0) >= MOST_OPEN:
            yield False
            return
        self._open[name] = self._open.get(name, 0) + 1
        try:
            yield True
        finally:
            self._open[name] -= 1
            self._seen[name] = self._clock()

    async def stop(self, name: str) -> None:
        process = self._running.pop(name, None)
        self._seen.pop(name, None)
        if process is None or process.returncode is not None:
            return
        process.terminate()  # the gateway stops its own Postgres on the way out
        try:
            await asyncio.wait_for(process.wait(), timeout=20)
        except TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)  # and whatever it started
            await process.wait()
        log.info("demo.stop", extra={"visitor": name})

    async def sweep(self) -> None:
        """Stop the Enzo of each invite taken away, then delete its folders; stop the Enzo of
        each expired invite (its folders stay); stop visitors who left a while ago; note whose
        folders are full."""
        if not invites.exists(self._root):
            log.warning("demo.no_invites_file")  # a mistake, not "delete everyone"
            return
        kept = invites.load(self._root)
        for name in [n for n in self._running if n not in kept or kept[n].expired()]:
            await self.stop(name)
        now = self._clock()
        for name in self._alive():
            away = now - self._seen.get(name, now)
            if not self._open.get(name) and away >= self._idle_s:
                await self.stop(name)
        visitors = self._root / invites.VISITORS
        if visitors.is_dir():
            for home in visitors.iterdir():
                if home.name not in kept and home.name not in self._running:
                    shutil.rmtree(home, ignore_errors=True)
                    log.info("demo.deleted", extra={"visitor": home.name})
        sizes = {n: await asyncio.to_thread(_size, invites.folder(self._root, n)) for n in kept}
        self.full = {n for n, size in sizes.items() if size > MOST_FOLDER_BYTES}

    async def close(self) -> None:
        await asyncio.gather(*(self.stop(n) for n in list(self._running)))


def _same_site(request: Request) -> bool:
    """A change sent by a page on the demo's own address (or by no page at all)."""
    if request.headers.get("sec-fetch-site") in ("cross-site", "same-site"):
        return False
    origin = request.headers.get("origin")
    if origin is None:
        return True
    parts = urlsplit(origin)
    return parts.scheme in ("http", "https") and parts.netloc == request.headers.get("host")


BUSY = "Too many requests open at once: close a tab or two"
TOO_BIG = "That is too big for the demo."


def _wants_page(request: Request) -> bool:
    return request.method == "GET" and "text/html" in request.headers.get("accept", "")


class _Door:
    """What the door's routes share: the demo folder, the visitors, how they are reached."""

    def __init__(self, root: Path, visitors: Visitors, http: httpx2.AsyncClient) -> None:
        self.root = root
        self.visitors = visitors
        self.http = http

    async def invited(self, request: Request) -> Response:
        invite = invites.find(self.root, request.path_params["token"])
        if invite is None:
            return HTMLResponse(NO_INVITE, status_code=404)
        if request.method == "POST":
            if not _same_site(request):
                return HTMLResponse(NO_INVITE, status_code=403)
        elif (other := invites.find(self.root, request.cookies.get(COOKIE))) and other != invite:
            return HTMLResponse(SWITCH)
        to_home = RedirectResponse("/", status_code=303)
        local = request.url.hostname in ("127.0.0.1", "localhost")
        to_home.set_cookie(
            COOKIE,
            invite.token,
            max_age=COOKIE_DAYS * 86_400,
            httponly=True,
            secure=not local,
            samesite="lax",
        )
        return to_home

    def _refused(self, request: Request, invite: Invite) -> Response | None:
        """Why the visitor's request goes no further, if it does not."""
        if request.method in CHANGES and not _same_site(request):
            refused = {"detail": "refused: this request came from another website"}
            return JSONResponse(refused, status_code=403)
        if request.method in CHANGES and invite.name in self.visitors.full:
            full = {"detail": "Your demo Enzo has no room left for more. Install Enzo to go on."}
            return JSONResponse(full, status_code=507)
        size = request.headers.get("content-length", "0")
        if not size.isdigit() or int(size) > MOST_BODY_BYTES:
            return JSONResponse({"detail": TOO_BIG}, status_code=413)
        return None

    async def _not_up(self, request: Request, invite: Invite) -> Response | None:
        """A page or answer for while the visitor's Enzo is not answering yet."""
        try:
            if await self.visitors.ready(invite):
                return None
        except DemoFullError:
            if _wants_page(request):
                return HTMLResponse(FULL, status_code=503)
            return JSONResponse({"detail": "The demo is busy: try again in a minute"}, 503)
        if _wants_page(request):
            return HTMLResponse(STARTING, status_code=503)
        return JSONResponse({"detail": "Your Enzo is starting: try again soon"}, 503)

    async def forward(self, request: Request) -> Response:
        invite = invites.find(self.root, request.cookies.get(COOKIE))
        if invite is None:
            return HTMLResponse(NO_INVITE, status_code=403)
        if (refused := self._refused(request, invite)) or (
            refused := await self._not_up(request, invite)
        ):
            return refused
        with contextlib.ExitStack() as held:
            if not held.enter_context(self.visitors.opened(invite.name)):
                return JSONResponse({"detail": BUSY}, status_code=429)
            return await self._pass_on(request, invite, held.pop_all())

    async def _pass_on(
        self, request: Request, invite: Invite, held: contextlib.ExitStack
    ) -> Response:
        """The visitor's request sent to their Enzo, and its answer streamed back. ``held`` is
        released once the answer has been sent (or could not be)."""
        headers = [(k, v) for k, v in request.headers.items() if k not in DROPPED]
        headers.append(("authorization", f"Bearer {invites.token_of(self.root, invite.name)}"))
        # The path and query exactly as the browser sent them.
        target = request.scope["raw_path"].decode("latin-1")
        if query := request.scope["query_string"].decode("latin-1"):
            target += f"?{query}"

        async def body() -> AsyncIterator[bytes]:
            sent = 0
            async for chunk in request.stream():
                sent += len(chunk)
                if sent > MOST_BODY_BYTES:  # a body sent in chunks, with no length
                    raise TooBigError
                yield chunk

        sent = self.http.build_request(
            request.method,
            f"http://127.0.0.1:{invite.port}{target}",
            headers=headers,
            content=body(),
        )
        try:
            answer = await self.http.send(sent, stream=True)
        except TooBigError:
            held.close()
            return JSONResponse({"detail": TOO_BIG}, status_code=413)
        except httpx2.HTTPError:
            held.close()
            return JSONResponse({"detail": "Your Enzo did not answer: try again"}, 502)

        async def done() -> None:
            try:
                await answer.aclose()
            finally:
                held.close()

        streamed = StreamingResponse(
            answer.aiter_raw(), status_code=answer.status_code, background=BackgroundTask(done)
        )
        # As sent, repeated headers (Set-Cookie) and the body's own length included.
        streamed.raw_headers = [
            (k.encode("latin-1"), v.encode("latin-1"))
            for k, v in answer.headers.multi_items()
            if k.lower() not in DROPPED_BACK
        ]
        return streamed


def door(
    root: Path, here: dict[str, str] | None = None, http: httpx2.AsyncClient | None = None
) -> Starlette:
    """The front door's app, for the demo folder ``root``. ``here``: the environment visitors'
    Enzos take the model key from (this process's); ``http``: how they are reached."""
    http = http or httpx2.AsyncClient(
        # Streams stay open as long as a page is (no read limit), but no visitor's requests
        # wait on a pool another visitor filled: no cap across visitors (MOST_OPEN is per
        # visitor), and a pool wait that ends.
        timeout=httpx2.Timeout(None, connect=5.0, pool=10.0),
        limits=httpx2.Limits(max_connections=None, max_keepalive_connections=64),
        follow_redirects=False,
    )
    visitors = Visitors(root, dict(os.environ) if here is None else here, http)
    routes_for = _Door(root, visitors, http)

    @contextlib.asynccontextmanager
    async def lifespan(_app: Starlette) -> AsyncIterator[None]:
        async def sweeping() -> None:
            while True:
                try:
                    await visitors.sweep()
                except Exception:  # one bad sweep (a hand-edited file) must not end them all
                    log.exception("demo.sweep_failed")
                await asyncio.sleep(SWEEP_SECONDS)

        sweeper = asyncio.create_task(sweeping())
        try:
            yield
        finally:
            sweeper.cancel()
            await visitors.close()
            await http.aclose()

    every = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
    routes = [
        Route("/i/{token}", routes_for.invited, methods=["GET", "POST"]),
        Route("/{path:path}", routes_for.forward, methods=every),
    ]
    app = Starlette(routes=routes, lifespan=lifespan)
    # The door's own pages too; a visitor's Enzo sets the same headers on what it sends.
    app.add_middleware(SecurityHeaders)
    app.state.visitors = visitors
    return app
