"""An in-process fake of GitHub's OAuth device flow, rotating refresh, and GET /user."""

import json
from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import parse_qs

import httpx2


@dataclass
class DeviceSession:
    client_id: str
    device_code: str
    user_code: str
    scope: str
    state: Literal["pending", "approved", "denied", "expired"] = "pending"
    slow_down_next: bool = False
    slow_down_interval: int | None = 10


@dataclass
class IssuedGrant:
    login: str
    access_token: str
    refresh_token: str | None
    scope: str
    revoked: bool = False
    expired_access: bool = False


class FakeGitHubOAuth:
    """Simulates GitHub device flow, rotating OAuth tokens, and GET /user over httpx2."""

    def __init__(self, *, client_id: str = "Iv1.0123456789abcdef", login: str = "octocat") -> None:
        self.client_id = client_id
        self.login = login
        self.interval = 5
        self.expires_in = 900
        self.token_expires_in: int | None = 28800
        self.refresh_expires_in: int | None = 15897600
        self.issue_refresh = True
        self.start_error: tuple[int, dict[str, object]] | None = None
        self.refresh_status: int | None = None
        self.user_status: int | None = None
        self.user_body: dict[str, object] | None = None
        self.poll_status: int | None = None
        self.poll_rate_limit_retry_after: str | None = None
        self.sessions: dict[str, DeviceSession] = {}
        self.grants: list[IssuedGrant] = []
        self.requests: list[tuple[str, str, dict[str, str]]] = []
        self.refreshes = 0
        #: How many accounts gave the GitHub App repositories; None: GitHub fails to say.
        self.installations: int | None = 1
        self._seq = 0
        self._on_token_poll: object = None

    def client(self) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(transport=httpx2.MockTransport(self.handle))

    def transport(self) -> httpx2.MockTransport:
        return httpx2.MockTransport(self.handle)

    def approve_latest(self) -> DeviceSession:
        session = list(self.sessions.values())[-1]
        session.state = "approved"
        return session

    def deny_latest(self) -> DeviceSession:
        session = list(self.sessions.values())[-1]
        session.state = "denied"
        return session

    def expire_latest(self) -> DeviceSession:
        session = list(self.sessions.values())[-1]
        session.state = "expired"
        return session

    def revoke_all(self) -> None:
        for grant in self.grants:
            grant.revoked = True

    def expire_access_tokens(self) -> None:
        for grant in self.grants:
            grant.expired_access = True

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        path = request.url.path
        form = (
            {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            if request.content
            else {}
        )
        self.requests.append((request.method, path, form))

        if request.method == "POST" and path == "/login/device/code":
            return self._device_code(form)
        if request.method == "POST" and path == "/login/oauth/access_token":
            return self._access_token(form)
        if request.method == "GET" and path == "/user":
            return self._user(request)
        if request.method == "GET" and path == "/user/installations":
            if self.installations is None:
                return httpx2.Response(502)
            return httpx2.Response(200, json={"total_count": self.installations})
        return httpx2.Response(404, json={"message": "Not Found"})

    def _device_code(self, form: dict[str, str]) -> httpx2.Response:
        if self.start_error is not None:
            status, body = self.start_error
            return httpx2.Response(status, json=body)
        if form.get("client_id") != self.client_id:
            return httpx2.Response(404, json={"error": "incorrect_client_credentials"})
        self._seq += 1
        device_code = f"dc_{self._seq:04d}"
        user_code = f"WDJB-{self._seq:04d}"
        self.sessions[device_code] = DeviceSession(
            client_id=self.client_id,
            device_code=device_code,
            user_code=user_code,
            scope=form.get("scope", ""),
        )
        return httpx2.Response(
            200,
            json={
                "device_code": device_code,
                "user_code": user_code,
                "verification_uri": "https://github.com/login/device",
                "expires_in": self.expires_in,
                "interval": self.interval,
            },
        )

    def _access_token(self, form: dict[str, str]) -> httpx2.Response:
        if "client_secret" in form:
            return httpx2.Response(400, json={"error": "invalid_request"})
        grant_type = form.get("grant_type")
        if grant_type == "urn:ietf:params:oauth:grant-type:device_code":
            return self._device_poll(form)
        if grant_type == "refresh_token":
            return self._refresh(form)
        return httpx2.Response(400, json={"error": "unsupported_grant_type"})

    def _device_poll(self, form: dict[str, str]) -> httpx2.Response:
        if callable(self._on_token_poll):
            self._on_token_poll()
        if self.poll_status is not None:
            headers = (
                {"Retry-After": self.poll_rate_limit_retry_after}
                if self.poll_rate_limit_retry_after
                else {}
            )
            return httpx2.Response(self.poll_status, json={"error": "rate_limit"}, headers=headers)
        session = self.sessions.get(form.get("device_code", ""))
        if session is None or form.get("client_id") != session.client_id:
            return httpx2.Response(200, json={"error": "incorrect_device_code"})
        if session.slow_down_next:
            session.slow_down_next = False
            payload: dict[str, object] = {"error": "slow_down"}
            if session.slow_down_interval is not None:
                payload["interval"] = session.slow_down_interval
            return httpx2.Response(200, json=payload)
        if session.state != "approved":
            errors = {
                "pending": "authorization_pending",
                "denied": "access_denied",
                "expired": "expired_token",
            }
            return httpx2.Response(200, json={"error": errors[session.state]})
        grant = self._new_grant(session.scope)
        return httpx2.Response(200, json=self._token_payload(grant))

    def _refresh(self, form: dict[str, str]) -> httpx2.Response:
        self.refreshes += 1
        if self.refresh_status is not None:
            return httpx2.Response(self.refresh_status, json={"error": "server_error"})
        if form.get("client_id") != self.client_id:
            return httpx2.Response(200, json={"error": "incorrect_client_credentials"})
        refresh_token = form.get("refresh_token")
        grant = next(
            (g for g in self.grants if g.refresh_token == refresh_token and not g.revoked),
            None,
        )
        if grant is None:
            # GitHub often returns HTTP 200 with error=bad_refresh_token when rotated/revoked.
            return httpx2.Response(200, json={"error": "bad_refresh_token"})
        # Single-use rotation: invalidate old grant and issue a new pair.
        grant.revoked = True
        rotated = self._new_grant(grant.scope)
        return httpx2.Response(200, json=self._token_payload(rotated))

    def _new_grant(self, scope: str) -> IssuedGrant:
        self._seq += 1
        refresh = f"ghr_fake_refresh_{self._seq:04d}_{'r' * 20}" if self.issue_refresh else None
        grant = IssuedGrant(
            login=self.login,
            access_token=f"ghu_fake_access_{self._seq:04d}_{'a' * 20}",
            refresh_token=refresh,
            scope=scope,
        )
        self.grants.append(grant)
        return grant

    def _token_payload(self, grant: IssuedGrant) -> dict[str, object]:
        payload: dict[str, object] = {
            "access_token": grant.access_token,
            "token_type": "bearer",
            "scope": grant.scope,
        }
        if self.token_expires_in is not None:
            payload["expires_in"] = self.token_expires_in
        if grant.refresh_token is not None:
            payload["refresh_token"] = grant.refresh_token
        if self.refresh_expires_in is not None and grant.refresh_token is not None:
            payload["refresh_token_expires_in"] = self.refresh_expires_in
        return payload

    def _user(self, request: httpx2.Request) -> httpx2.Response:
        if self.user_status is not None:
            return httpx2.Response(
                self.user_status,
                json=self.user_body if self.user_body is not None else {"message": "error"},
            )
        auth = request.headers.get("authorization", "")
        token = auth.removeprefix("Bearer ") if auth.startswith("Bearer ") else ""
        grant = next(
            (
                g
                for g in self.grants
                if g.access_token == token and not g.revoked and not g.expired_access
            ),
            None,
        )
        if grant is None:
            return httpx2.Response(401, json={"message": "Bad credentials"})
        return httpx2.Response(200, json=self.user_body or {"login": grant.login})


@dataclass
class FakeClock:
    monotonic_s: float = 100.0
    events: list[str] = field(default_factory=list)

    def monotonic(self) -> float:
        return self.monotonic_s

    def advance(self, seconds: float) -> None:
        self.monotonic_s += seconds


def token_poll_requests(fake: FakeGitHubOAuth) -> list[dict[str, str]]:
    return [
        form
        for _method, path, form in fake.requests
        if path == "/login/oauth/access_token"
        and form.get("grant_type") == "urn:ietf:params:oauth:grant-type:device_code"
    ]


def refresh_requests(fake: FakeGitHubOAuth) -> list[dict[str, str]]:
    return [
        form
        for _method, path, form in fake.requests
        if path == "/login/oauth/access_token" and form.get("grant_type") == "refresh_token"
    ]


def auth_header_of(request: httpx2.Request) -> str:
    return request.headers.get("authorization", "")


def json_body(response: httpx2.Response) -> dict[str, object]:
    loaded = json.loads(response.content)
    assert isinstance(loaded, dict)
    return loaded
