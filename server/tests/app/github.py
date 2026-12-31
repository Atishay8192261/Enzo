"""A stand-in for GitHub's pages and API, for signing in from a real browser (ADR 0127).

It checks what GitHub checks: the return address, PKCE and the client secret. ``python -m
tests.app.github`` is the gateway's own command with GitHub's addresses pointed here. It proves
Enzo's side of the round trip, never what the real GitHub does or shows.
"""

import base64
import hashlib
import json
import os
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

from enzo import cli
from enzo.accounts import github as sign_in
from enzo.connectors import github as connector
from tests.fakes import fake_key

SECRET = fake_key("github-app-secret")


@dataclass
class GitHub:
    url: str = ""
    #: Where the app's settings say the browser goes after choosing repositories.
    setup_url: str = ""
    installed: bool = False
    renewals: int = 0
    ended: bool = False
    challenges: dict[str, tuple[str, str]] = field(default_factory=dict)

    def page(self, path: str, query: dict[str, str]) -> str | None:
        if path == "/login/oauth/authorize":
            code = f"code-{len(self.challenges)}"
            back = query["redirect_uri"]
            self.challenges[code] = (query["code_challenge"], back)
            yes = f"{back}?{urlencode({'code': code, 'state': query['state']})}"
            no = f"{back}?{urlencode({'error': 'access_denied', 'state': query['state']})}"
            return f'<a href="{escape(yes)}">Authorize</a> <a href="{escape(no)}">Cancel</a>'
        if path == "/install":
            return '<a href="/install/done">Install</a>'
        return None

    def token(self, form: dict[str, str]) -> dict[str, Any]:
        if form.get("client_secret") != SECRET:
            return {"error": "incorrect_client_credentials"}
        if form.get("grant_type") == "refresh_token":
            if self.ended:
                return {"error": "bad_refresh_token"}
            self.renewals += 1
            return self.tokens()
        challenge, back = self.challenges.pop(form["code"], ("", ""))
        digest = hashlib.sha256(form["code_verifier"].encode()).digest()
        proof = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
        if (proof, form["redirect_uri"]) != (challenge, back):
            return {"error": "bad_verification_code"}
        self.ended = False
        return self.tokens()

    def end(self, path: str, signed: str, token: str) -> int:
        """Ending the app's access: signed with the client ID and secret, and a token that works."""
        client_id = path.removeprefix("/applications/").removesuffix("/grant")
        basic = base64.b64encode(f"{client_id}:{SECRET}".encode()).decode()
        if signed != f"Basic {basic}":
            return 401
        if self.ended or token != f"ghu_made_up_{self.renewals}":
            return 404
        self.ended = True
        return 204

    def tokens(self) -> dict[str, Any]:
        return {
            "access_token": f"ghu_made_up_{self.renewals}",
            "refresh_token": "ghr_made_up",
            "expires_in": 28800,
            "refresh_token_expires_in": 15897600,
        }


@contextmanager
def github() -> Iterator[GitHub]:
    fake = GitHub()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            split = urlsplit(self.path)
            if split.path == "/install/done":
                fake.installed = True
                self.send_response(302)
                self.send_header("Location", f"{fake.setup_url}?installation_id=1")
                self.end_headers()
                return
            if split.path == "/user" and fake.ended:
                return self._send("{}", "application/json", 401)
            if split.path == "/user":
                return self._send(json.dumps({"login": "ada"}), "application/json")
            if split.path == "/user/installations":
                return self._send(
                    json.dumps({"total_count": int(fake.installed)}), "application/json"
                )
            found = fake.page(split.path, {k: v[0] for k, v in parse_qs(split.query).items()})
            return self._send(found or "", "text/html", 200 if found else 404)

        def do_POST(self) -> None:
            raw = self.rfile.read(int(self.headers["Content-Length"])).decode()
            form = {k: v[0] for k, v in parse_qs(raw).items()}
            if self.path == "/login/device/code":
                body: dict[str, Any] = {
                    "device_code": "device",
                    "user_code": "WDJB-0001",
                    "verification_uri": "https://github.com/login/device",
                    "expires_in": 900,
                    "interval": 5,
                }
            elif "device_code" in form:
                body = {"error": "authorization_pending"}
            else:
                body = fake.token(form)
            self._send(json.dumps(body), "application/json")

        def do_DELETE(self) -> None:
            token = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["access_token"]
            self.send_response(fake.end(self.path, self.headers["Authorization"], token))
            self.end_headers()

        def _send(self, body: str, kind: str, status: int = 200) -> None:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body.encode())))
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, format: str, *args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    fake.url = f"http://127.0.0.1:{server.server_port}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield fake
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def serve() -> int:
    """``enzo serve``, with GitHub's addresses at the stand-in, and this port one GitHub knows."""
    url, port = os.environ["GITHUB_STAND_IN"], int(os.environ["ENZO_PORT"])
    sign_in.AUTHORIZE_URL = f"{url}/login/oauth/authorize"
    sign_in.TOKEN_URL = f"{url}/login/oauth/access_token"
    sign_in.DEVICE_CODE_URL = f"{url}/login/device/code"
    sign_in.CALLBACK_PORTS = (port, port)
    sign_in.HOME_PORT = port
    sign_in.GitHubApp.install_url = f"{url}/install"  # type: ignore[method-assign,assignment]
    connector.REST = url
    connector.MCP_URL = f"{url}/mcp/"
    return cli.main(["serve"])


if __name__ == "__main__":
    sys.exit(serve())
