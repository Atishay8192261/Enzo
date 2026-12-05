"""Refuse changes a web page on another site asks for (cross-site request forgery).

Any page the user visits can make their browser POST to ``127.0.0.1``. JSON routes already refuse
bodies a page can send without asking (422), but a bodyless POST (stop a helper, check a watch)
or a DELETE needs no body. Browsers name the page that sent a request in ``Origin`` (and
``Sec-Fetch-Site``); Enzo's own apps either send no ``Origin`` (the terminal) or the gateway's own
(the web app). So a state-changing request from any other origin, a local page on another port
included, is refused before it reaches a route.
"""

from collections.abc import Iterable
from urllib.parse import urlsplit

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

#: Methods that change something. GET stays open: the sign-in callbacks are pages a provider
#: sends the browser to, and every GET only reads.
CHANGES = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class SameSiteOnly:
    def __init__(self, app: ASGIApp, hosts: Iterable[str]) -> None:
        self.app = app
        self._hosts = frozenset(h.lower() for h in hosts)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] in CHANGES and not self._ours(scope):
            refused = JSONResponse(
                {"detail": "refused: this request came from another website"}, status_code=403
            )
            await refused(scope, receive, send)
            return
        await self.app(scope, receive, send)

    def _ours(self, scope: Scope) -> bool:
        headers = dict(scope["headers"])
        # "same-site" too: another port on localhost is another program's page.
        if headers.get(b"sec-fetch-site") in (b"cross-site", b"same-site"):
            return False
        origin = headers.get(b"origin")
        if origin is None:
            return True  # not a web page: the terminal app, the SDK, curl
        # Same origin only: the page must come from the address the request was sent to (the
        # gateway serving its web app, or Vite's dev server forwarding with the Host kept).
        # "null" (a sandboxed frame) has no host.
        parts = urlsplit(origin.decode("latin-1"))
        host = headers.get(b"host", b"").decode("latin-1").lower()
        return (
            parts.scheme == "http"
            and parts.netloc == host
            and (parts.hostname or "") in self._hosts
        )
