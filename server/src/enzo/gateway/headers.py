"""Headers every gateway response carries, so a browser holds the web app to Enzo's own origin.

The web app renders model output, which is untrusted. Markdown is already rendered without raw
HTML and without loading images, so these are a second wall, not the first one:

- ``frame-ancestors 'none'`` and ``X-Frame-Options``: no other page can show Enzo in a frame and
  trick a click onto Allow (clickjacking).
- ``script-src 'self'``: only the web app's own files run; an injected script, inline or from
  another site, is refused.
- ``connect-src``/``img-src``/``font-src``/``media-src 'self'``: the page talks to and loads from
  the gateway only (and the ``blob:`` and ``data:`` copies it makes of what the gateway sent), so
  nothing it shows can send what it reads to another site. An Enzo-made web page read inside the
  app shows no images from other sites for the same reason; the downloaded file still does.
- ``base-uri``/``object-src 'none'``, ``form-action 'self'``: no ``<base>`` rewrites, no plugins,
  no forms posting elsewhere.

Styles keep ``'unsafe-inline'``: React sets ``style`` on elements, and a style cannot run code.
A route that sets its own policy (a downloaded file, an image, a sign-in page) keeps it.
"""

from starlette.types import ASGIApp, Message, Receive, Scope, Send

#: The web app's policy (see the module docstring for each part).
POLICY = "; ".join(
    (
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data: blob:",
        "font-src 'self' data:",
        "media-src 'self' blob:",
        "connect-src 'self'",
        "worker-src 'self'",
        "manifest-src 'self'",
        "object-src 'none'",
        "base-uri 'none'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    )
)

#: Added to a response that does not already set the header.
HEADERS: tuple[tuple[bytes, bytes], ...] = (
    (b"content-security-policy", POLICY.encode()),
    (b"x-frame-options", b"DENY"),
    (b"x-content-type-options", b"nosniff"),
    # The gateway's own pages still send it (same origin); other sites never see Enzo's paths.
    (b"referrer-policy", b"same-origin"),
)


class SecurityHeaders:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                present = {name.lower() for name, _ in headers}
                headers += [(n, v) for n, v in HEADERS if n not in present]
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, with_headers)
