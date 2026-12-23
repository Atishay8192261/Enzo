"""The notes server (notes_server.py) behind OAuth sign-in, for the sign-in tests (ADR 0098).

It plays the whole MCP authorization flow: the 401 that names its protected-resource metadata,
the two metadata documents, dynamic client registration, the authorization step (answered with
a redirect, which the test follows by hand), PKCE, and the token endpoint with refresh. Tokens
are made up at runtime. Standard library, Starlette and the notes server only.
"""

import base64
import hashlib
import secrets
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode

from mcp.server.mcpserver import MCPServer
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response
from starlette.routing import Route

from tests.connectors.notes_server import Notes, notes_app


@dataclass
class OAuth:
    #: Publish a registration endpoint (a server without one cannot be signed in to).
    registration: bool = True
    #: Seconds an access token lives, as the token endpoint says.
    expires_in: int | None = 3600
    #: The token endpoint refuses every refresh (the person must sign in again).
    refuse_refresh: bool = False
    #: Where the token endpoint is, as the metadata says (Sentry's, for one, is not at /token).
    token_path: str = "/token"
    #: The token endpoint's host, when it is not the service's own ("localhost" is another name
    #: for this computer); and the hosts it was asked at.
    token_host: str | None = None
    asked_at: list[str] = field(default_factory=list)
    #: Every issued token that still works.
    access: set[str] = field(default_factory=set)
    refresh: set[str] = field(default_factory=set)
    clients: list[dict[str, Any]] = field(default_factory=list)
    refreshed: int = 0
    #: What the token endpoint last saw on a refresh: the form fields.
    last_refresh: dict[str, str] = field(default_factory=dict)
    _codes: dict[str, tuple[str, str]] = field(default_factory=dict)

    def revoke(self) -> None:
        self.access.clear()
        self.refresh.clear()


def oauth_notes_app(  # noqa: PLR0915 - one small server
    state: Notes, oauth: OAuth, server: MCPServer | None = None
) -> Any:
    """``server``: other tools than the notes server's."""
    inner = notes_app(state, server)

    def base_of(request: Request) -> str:
        return f"http://{request.headers['host']}"

    def token_base_of(request: Request) -> str:
        port = request.url.port
        return f"http://{oauth.token_host}:{port}" if oauth.token_host else base_of(request)

    async def resource(request: Request) -> Response:
        base = base_of(request)
        return JSONResponse({"resource": f"{base}/mcp", "authorization_servers": [base]})

    async def metadata(request: Request) -> Response:
        base = base_of(request)
        body: dict[str, Any] = {
            "issuer": base,
            "authorization_endpoint": f"{base}/authorize",
            "token_endpoint": f"{token_base_of(request)}{oauth.token_path}",
            "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code", "refresh_token"],
            "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": ["none"],
        }
        if oauth.registration:
            body["registration_endpoint"] = f"{base}/register"
        return JSONResponse(body)

    async def register(request: Request) -> Response:
        if not oauth.registration:
            return JSONResponse({"error": "no registration"}, status_code=404)
        asked = await request.json()
        client = {**asked, "client_id": secrets.token_urlsafe(8)}
        oauth.clients.append(client)
        return JSONResponse(client, status_code=201)

    async def authorize(request: Request) -> Response:
        q = request.query_params
        client = next((c for c in oauth.clients if c["client_id"] == q.get("client_id")), None)
        if client is None or q.get("redirect_uri") not in client["redirect_uris"]:
            return JSONResponse({"error": "unknown client"}, status_code=400)
        code = secrets.token_urlsafe(12)
        oauth._codes[code] = (q["code_challenge"], q["client_id"])
        back = urlencode({"code": code, "state": q["state"]})
        return RedirectResponse(f"{q['redirect_uri']}?{back}", status_code=302)

    async def token(request: Request) -> Response:
        form = {k: str(v) for k, v in (await request.form()).items()}
        oauth.asked_at.append(request.url.hostname or "")
        if form.get("grant_type") == "authorization_code":
            challenge, client_id = oauth._codes.pop(form.get("code", ""), ("", ""))
            digest = hashlib.sha256(form.get("code_verifier", "").encode()).digest()
            proven = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
            if not challenge or proven != challenge or form.get("client_id") != client_id:
                return JSONResponse({"error": "invalid_grant"}, status_code=400)
        elif form.get("grant_type") == "refresh_token":
            oauth.last_refresh = form
            if oauth.refuse_refresh or form.get("refresh_token") not in oauth.refresh:
                return JSONResponse({"error": "invalid_grant"}, status_code=400)
            oauth.refresh.discard(form["refresh_token"])
            oauth.refreshed += 1
        else:
            return JSONResponse({"error": "unsupported_grant_type"}, status_code=400)
        fresh = {"access_token": secrets.token_urlsafe(16), "token_type": "Bearer"}
        fresh["refresh_token"] = secrets.token_urlsafe(16)
        oauth.access.add(fresh["access_token"])
        oauth.refresh.add(fresh["refresh_token"])
        body: dict[str, Any] = dict(fresh)
        if oauth.expires_in is not None:
            body["expires_in"] = oauth.expires_in
        return JSONResponse(body)

    meta = Starlette(
        routes=[
            Route("/.well-known/oauth-protected-resource{rest:path}", resource),
            Route("/.well-known/oauth-authorization-server{rest:path}", metadata),
            Route("/register", register, methods=["POST"]),
            Route("/authorize", authorize),
            Route(oauth.token_path, token, methods=["POST"]),
        ]
    )

    async def app(scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] == "lifespan":  # the MCP session manager starts here
            await inner(scope, receive, send)
            return
        if scope["path"] != "/mcp":
            await meta(scope, receive, send)
            return
        headers = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
        bearer = headers.get("authorization", "").removeprefix("Bearer ")
        if bearer not in oauth.access:
            host = headers["host"]
            challenge = (
                f'Bearer resource_metadata="http://{host}/.well-known/oauth-protected-resource/mcp"'
            )
            answer = JSONResponse(
                {"error": "invalid_token"},
                status_code=401,
                headers={"www-authenticate": challenge},
            )
            await answer(scope, receive, send)
            return
        await inner(scope, receive, send)

    return app
