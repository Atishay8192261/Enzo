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
import sys
from collections.abc import AsyncIterator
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
from enzo.gateway.origin import CHANGES

log = logging.getLogger("enzo.demo")

COOKIE = "enzo_demo"
#: How long an invite link keeps a browser signed in to the demo.
COOKIE_DAYS = 30
#: How often taken-away invites are looked for.
SWEEP_SECONDS = 30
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


class Visitors:
    """Each invited visitor's Enzo: started on their first request, stopped when the invite is
    taken away or the door closes."""

    def __init__(self, root: Path, here: dict[str, str], http: httpx2.AsyncClient) -> None:
        self._root = root
        self._here = here
        self._http = http
        self._running: dict[str, asyncio.subprocess.Process] = {}

    async def ready(self, invite: Invite) -> bool:
        """The visitor's Enzo answers now (started if it was not running)."""
        process = self._running.get(invite.name)
        if process is None or process.returncode is not None:
            self._running[invite.name] = await asyncio.create_subprocess_exec(
                sys.executable,
                "-m",
                "enzo.cli",
                "serve",
                "--service",
                env=invites.environment(self._root, invite, self._here),
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            log.info("demo.start", extra={"visitor": invite.name})
            return False
        try:
            answer = await self._http.get(f"http://127.0.0.1:{invite.port}/healthz", timeout=2.0)
        except httpx2.HTTPError:
            return False
        return answer.status_code == 200

    async def stop(self, name: str) -> None:
        process = self._running.pop(name, None)
        if process is None or process.returncode is not None:
            return
        process.terminate()  # the gateway stops its own Postgres on the way out
        try:
            await asyncio.wait_for(process.wait(), timeout=20)
        except TimeoutError:
            process.kill()
            await process.wait()
        log.info("demo.stop", extra={"visitor": name})

    async def sweep(self) -> None:
        """Stop the Enzo of each invite taken away, then delete its folders."""
        kept = invites.load(self._root)
        for name in [n for n in self._running if n not in kept]:
            await self.stop(name)
        visitors = self._root / invites.VISITORS
        if visitors.is_dir():
            for home in visitors.iterdir():
                if home.name not in kept and home.name not in self._running:
                    shutil.rmtree(home, ignore_errors=True)
                    log.info("demo.deleted", extra={"visitor": home.name})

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


def door(
    root: Path, here: dict[str, str] | None = None, http: httpx2.AsyncClient | None = None
) -> Starlette:
    """The front door's app, for the demo folder ``root``. ``here``: the environment visitors'
    Enzos take the model key from (this process's); ``http``: how they are reached."""
    http = http or httpx2.AsyncClient(
        timeout=httpx2.Timeout(None, connect=5.0), follow_redirects=False
    )
    visitors = Visitors(root, dict(os.environ) if here is None else here, http)

    async def invited(request: Request) -> Response:
        invite = invites.find(root, request.path_params["token"])
        if invite is None:
            return HTMLResponse(NO_INVITE, status_code=404)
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

    async def forward(request: Request) -> Response:
        invite = invites.find(root, request.cookies.get(COOKIE))
        if invite is None:
            return HTMLResponse(NO_INVITE, status_code=403)
        if request.method in CHANGES and not _same_site(request):
            refused = {"detail": "refused: this request came from another website"}
            return JSONResponse(refused, status_code=403)
        if not await visitors.ready(invite):
            if request.method == "GET" and "text/html" in request.headers.get("accept", ""):
                return HTMLResponse(STARTING, status_code=503)
            return JSONResponse({"detail": "Your Enzo is starting: try again soon"}, 503)
        headers = [(k, v) for k, v in request.headers.items() if k not in DROPPED]
        headers.append(("authorization", f"Bearer {invites.token_of(root, invite.name)}"))
        # The path and query exactly as the browser sent them.
        target = request.scope["raw_path"].decode("latin-1")
        if query := request.scope["query_string"].decode("latin-1"):
            target += f"?{query}"
        sent = http.build_request(
            request.method,
            f"http://127.0.0.1:{invite.port}{target}",
            headers=headers,
            content=request.stream(),
        )
        answer = await http.send(sent, stream=True)
        streamed = StreamingResponse(
            answer.aiter_raw(),
            status_code=answer.status_code,
            background=BackgroundTask(answer.aclose),
        )
        # As sent, repeated headers (Set-Cookie) and the body's own length included.
        streamed.raw_headers = [
            (k.encode("latin-1"), v.encode("latin-1"))
            for k, v in answer.headers.multi_items()
            if k.lower() not in DROPPED_BACK
        ]
        return streamed

    @contextlib.asynccontextmanager
    async def lifespan(_app: Starlette) -> AsyncIterator[None]:
        async def sweeping() -> None:
            while True:
                await visitors.sweep()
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
        Route("/i/{token}", invited, methods=["GET"]),
        Route("/{path:path}", forward, methods=every),
    ]
    app = Starlette(routes=routes, lifespan=lifespan)
    app.state.visitors = visitors
    return app
