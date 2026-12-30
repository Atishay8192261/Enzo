"""Sign in with GitHub: one click in the browser (ADR 0127), or a typed code (ADR 0073, 0113).

Two kinds of app at GitHub work here. Enzo's own is a **GitHub App** (:class:`GitHubApp`): it has
no scopes; the user chooses which repositories it reaches, on its install page. A client ID set in
``ENZO_GITHUB_CLIENT_ID`` is an **OAuth App**, asked for the ``repo`` scope.

**One click** (Enzo's own app, when this copy ships its client secret and runs on a port GitHub
knows): GitHub's sign-in page with a fresh ``state`` (used once) and PKCE verifier, then the
gateway's own callback, ``http://127.0.0.1:<port>/auth/github/callback``. With no repository
chosen yet, the tab goes on to GitHub's page for that, and Enzo asks GitHub until it has one.

**A typed code**, everywhere else:

GitHub OAuth Apps (default since Dec 2026, required for new apps from Jan 5, 2027) issue
expiring access tokens and rotating refresh tokens. Enzo uses the device flow with a public
``client_id`` (``ENZO_GITHUB_CLIENT_ID``) and no client secret:

1. ``POST https://github.com/login/device/code`` with ``client_id`` and ``scope="repo"``.
2. Poll ``POST https://github.com/login/oauth/access_token`` honoring ``interval``, ``slow_down``,
   monotonic expiry, and safe error handling.
3. Validate the authenticated user via ``GET https://api.github.com/user`` before saving tokens
   in the encrypted vault (``method="github"``, ``label=<login>``).
4. Refresh before expiry via ``POST https://github.com/login/oauth/access_token`` with
   ``grant_type=refresh_token``, serialized across callers and processes. A sign-in made in one
   click needs the client secret here; one made with a code must not send it.
5. Sign-out invalidates in-flight sign-ins, ends Enzo's access at GitHub and removes the tokens
   here. Ending it at GitHub needs the client secret: without one it is the user's step, in
   GitHub's application settings (ADR 0127).
"""

import asyncio
import logging
import re
import secrets
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, TypeGuard
from urllib.parse import urlencode

import httpx2
from pydantic import SecretStr

from enzo.accounts.answers import renewal_trouble, trouble
from enzo.accounts.google import challenge
from enzo.accounts.revoke import Revocation, revoke
from enzo.accounts.store import CredentialStore, GitHubCredential, held
from enzo.brain.errors import (
    AuthError,
    BrainError,
    ProviderConnectionError,
    ProviderServerError,
    ProviderTimeoutError,
    RateLimitError,
)
from enzo.connectors.github import app_installed, end_app_access, github_login, token_refused

log = logging.getLogger("enzo.accounts.github")

PROVIDER = "github"
DEVICE_CODE_URL = "https://github.com/login/device/code"
VERIFICATION_URL = "https://github.com/login/device"
TOKEN_URL = "https://github.com/login/oauth/access_token"  # noqa: S105 - endpoint URL, not a secret
AUTHORIZE_URL = "https://github.com/login/oauth/authorize"
PERMISSIONS_URL = "https://github.com/settings/applications"
CALLBACK_PATH = "/auth/github/callback"
#: The app's setup URL: where GitHub sends the browser once repositories are chosen.
INSTALLED_PATH = "/auth/github/installed"
#: The ports GitHub's page for the app lists: it sends a browser back to no other (ADR 0127).
CALLBACK_PORTS = (8787, 8788)
#: An app has one setup URL, so only an Enzo on this port gets the browser back at the end.
HOME_PORT = CALLBACK_PORTS[0]
SCOPE = "repo"
GRANT_TYPE_DEVICE = "urn:ietf:params:oauth:grant-type:device_code"

REFRESH_MARGIN = timedelta(minutes=2)
MAX_ATTEMPTS = 64
TERMINAL_TTL_S = 10 * 60
DEFAULT_INTERVAL_S = 5
MAX_CONSECUTIVE_ERRORS = 3
#: How long the user has to approve in the browser, and then to choose repositories.
BROWSER_TTL_S = 10 * 60
CHOOSE_TTL_S = 10 * 60
#: How often GitHub is asked whether repositories were chosen.
CHOOSE_INTERVAL_S = 3
#: Asked again when the browser comes back: GitHub may need a moment to know.
CAME_BACK_LOOKS = 3
LOOK_AGAIN_S = 1.0

#: Refresh errors that mean the sign-in ended for good: forget tokens and tell the user.
UNUSABLE_REFRESH = frozenset(
    {
        "bad_refresh_token",
        "invalid_grant",
        "refresh_token_expired",
        "incorrect_client_credentials",
        "unauthorized_client",
        "invalid_client",
        "access_denied",
    }
)

USE_A_TOKEN = "connect a GitHub token instead: /login github token"  # noqa: S105 - words, not a token
#: Enzo's own app was refused, which the user cannot fix at GitHub.
APP_REFUSED = (
    f"GitHub did not accept Enzo's sign-in. Run enzo update and try again, or {USE_A_TOKEN}"
)
USE_A_CODE = "use a code instead: /login github code"
#: GitHub refuses the client secret this Enzo ships: it was replaced (ADR 0127).
SECRET_REFUSED = f"This version's GitHub sign-in no longer works. Run enzo update, or {USE_A_CODE}"
#: Signed in here with one click by a copy of Enzo that has the secret; this one has none.
CANNOT_RENEW = (
    f"This copy of Enzo can't renew your GitHub sign-in. Run enzo update, or {USE_A_CODE}"
)
_CANCELLED = "The GitHub sign-in was cancelled, so nothing was connected."
_CANCEL_SAID = "GitHub sign-in cancelled."
_EXPIRED = "That GitHub sign-in expired. Start again: /login github"
#: Answers that mean GitHub refused the app or its secret, never the user.
_APP_ERRORS = frozenset({"incorrect_client_credentials", "invalid_client", "unauthorized_client"})
SIGN_IN_AGAIN = "GitHub ended Enzo's access to your account. Sign in again: /login github"


@dataclass(frozen=True)
class GitHubApp:
    """Enzo's own GitHub App. Its ID and name are public: they are on its page at GitHub."""

    client_id: str
    #: Its name in GitHub's addresses: github.com/apps/<slug>.
    slug: str
    #: The name GitHub's pages show.
    name: str
    #: Put in by the release build. Not a secret to anyone who opens the package (ADR 0127), but
    #: never shown or logged. None: this copy signs in with a code.
    client_secret: SecretStr | None = None

    @property
    def install_url(self) -> str:
        """Where the user chooses the repositories Enzo may use, now or later."""
        return f"https://github.com/apps/{self.slug}/installations/new"

    @property
    def choose_repositories(self) -> str:
        """What is left after signing in, and the way on when GitHub refuses it: Enzo sees only
        that no repository was given, never why."""
        return (
            "One step left: choose the repositories Enzo may use. GitHub calls it "
            f"{self.name}. In an organization, an owner may have to approve it. If GitHub won't "
            f"install it, {USE_A_TOKEN}"
        )


class SignInError(Exception):
    """A sign-in attempt failed. The message is safe to show to the user."""


class ThrottledError(Exception):
    """Too many sign-in attempts or provider rate limiting."""


@dataclass
class Attempt:
    """One GitHub sign-in in progress."""

    id: str
    client_id: str
    interval: int
    expires_in: int
    started: float
    expires_at: float
    next_poll_at: float
    epoch: int
    flow: Literal["browser", "device"] = "device"
    #: The typed code's: what the user types, and where.
    device_code: str = ""
    user_code: str = ""
    verification_url: str = ""
    #: One click's: single-use values only this gateway and the browser round trip see.
    state: str = field(default="", repr=False)
    verifier: str = field(default="", repr=False)
    redirect_uri: str = ""
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    status: Literal["pending", "connected", "failed"] = "pending"
    message: str | None = None
    finished_at: float | None = None
    consecutive_errors: int = 0
    #: Signed in, but no repository chosen yet: the page where the user does it.
    install_url: str | None = None
    login: str = ""
    #: The browser is on that page now: Enzo looks until this time for a repository.
    choosing_until: float | None = None
    looked_at: float = float("-inf")


class GitHubSignIn:
    """Sign-in in one click or with a code, rotating token renewal, and clean sign-out."""

    def __init__(  # noqa: PLR0913 - what it works with, keyword-only after the client
        self,
        store: CredentialStore,
        client_id: str,
        http: httpx2.AsyncClient,
        *,
        app: GitHubApp | None = None,
        port: int = HOME_PORT,
        on_change: Callable[[], None] = lambda: None,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._store = store
        self._client_id = client_id.strip()
        self._http = http
        self._app = app
        self._port = port
        self._on_change = on_change
        self._clock = clock
        self._now = now
        self._attempts: dict[str, Attempt] = {}
        self._poll_tasks: dict[str, asyncio.Task[None]] = {}
        self._epoch = 0
        self._renewing = asyncio.Lock()

    # ---------- signing in with one click ----------

    @property
    def one_click(self) -> bool:
        """Whether GitHub can send a browser back to this Enzo. If not, the user types a code."""
        return (
            self._app is not None
            and self._app.client_secret is not None
            and self._port in CALLBACK_PORTS
        )

    @property
    def comes_back_from_choosing(self) -> bool:
        """Whether GitHub's page for choosing repositories ends in this Enzo (one setup URL)."""
        return self._port == HOME_PORT

    def start_browser(self) -> Attempt:
        """Start a sign-in on GitHub's own page. Only when :attr:`one_click`."""
        self._forget_stale()
        self._make_room()
        started = self._clock()
        attempt = Attempt(
            id=secrets.token_urlsafe(16),
            client_id=self._client_id,
            interval=1,
            # Both steps, and a little more: the gateway says how it ended, never the app's clock.
            expires_in=BROWSER_TTL_S + CHOOSE_TTL_S + 30,
            started=started,
            expires_at=started + BROWSER_TTL_S,
            next_poll_at=started,
            epoch=self._epoch,
            flow="browser",
            state=secrets.token_urlsafe(32),
            verifier=secrets.token_urlsafe(64),
            redirect_uri=f"http://127.0.0.1:{self._port}{CALLBACK_PATH}",
        )
        self._attempts[attempt.id] = attempt
        return attempt

    def authorize_url(self, login_id: str) -> str | None:
        """GitHub's sign-in page for this attempt; None once it is over. Carries one-time values,
        never a token or the client secret."""
        self._forget_stale()
        attempt = self._attempts.get(login_id)
        if attempt is None or not attempt.state or self._clock() >= attempt.expires_at:
            return None
        params = {
            "client_id": attempt.client_id,
            "redirect_uri": attempt.redirect_uri,
            "state": attempt.state,
            "code_challenge": challenge(attempt.verifier),
            "code_challenge_method": "S256",
        }
        return f"{AUTHORIZE_URL}?{urlencode(params)}"

    async def finish(self, params: Mapping[str, str]) -> Attempt | None:
        """The browser came back from GitHub. None for a ``state`` Enzo is not waiting for:
        nothing is touched then. Each one is accepted once."""
        attempt = self._pending_for(params.get("state", ""))
        if attempt is None:
            return None
        async with attempt.lock:
            try:
                await self._complete(attempt, await self._exchange(attempt, params))
            except SignInError as exc:
                self._fail(attempt, str(exc))
        return attempt

    def _pending_for(self, state: str) -> Attempt | None:
        self._forget_stale()
        for attempt in self._attempts.values():
            if attempt.state and secrets.compare_digest(attempt.state.encode(), state.encode()):
                attempt.state = ""  # single use, from the first moment: a replay finds nothing
                return attempt
        return None

    async def _exchange(self, attempt: Attempt, params: Mapping[str, str]) -> dict[str, Any]:
        """The tokens for the code GitHub sent, which only this attempt's verifier unlocks."""
        if self._clock() >= attempt.expires_at:
            raise SignInError(_EXPIRED)
        if (refused := params.get("error")) is not None:
            code = _code(refused)
            log.warning("github sign-in page refused", extra={"error": code})
            if code == "access_denied":
                raise SignInError(_CANCELLED)
            msg = (
                f"GitHub sign-in failed ({code}). Nothing was connected. Try again, or {USE_A_CODE}"
            )
            raise SignInError(msg)
        code = params.get("code", "")
        secret = self._app.client_secret if self._app else None
        if not code or secret is None:
            msg = "GitHub's sign-in came back without a code. Start again: /login github"
            raise SignInError(msg)
        try:
            response = await self._http.post(
                TOKEN_URL,
                data={
                    "client_id": attempt.client_id,
                    "client_secret": secret.get_secret_value(),
                    "code": code,
                    "redirect_uri": attempt.redirect_uri,
                    "code_verifier": attempt.verifier,
                },
                headers={"Accept": "application/json"},
            )
        except httpx2.HTTPError as exc:
            log.warning("github code exchange unreachable", extra={"error": type(exc).__name__})
            msg = "Could not reach GitHub to finish signing in. Check the connection."
            raise SignInError(msg) from exc
        if _rate_limited(response):
            msg = "GitHub is busy right now, so nothing was connected. Try again in a few minutes."
            raise SignInError(msg)
        body = _json(response)
        error = _oauth_error(body)
        if response.status_code == httpx2.codes.OK and error is None:
            return body
        log.warning(
            "github code exchange refused",
            extra={"status": response.status_code, "error": error},
        )
        if error in _APP_ERRORS:
            raise SignInError(SECRET_REFUSED)
        if error == "bad_verification_code":
            raise SignInError(_EXPIRED)
        msg = f"GitHub could not finish the sign-in ({error or response.status_code}). Try again."
        raise SignInError(msg)

    async def came_back(self) -> Attempt | None:
        """The browser came back from the page where repositories are chosen; None when no sign-in
        waits for that. The address it came with can be made up (GitHub's own warning), so none of
        it is read: Enzo asks GitHub with the user's own token. Any website can open it too, so it
        never ends the wait, and many visits at once ask GitHub no more often than one."""
        waiting = [a for a in self._attempts.values() if a.choosing_until is not None]
        if not waiting:
            return None
        attempt = max(waiting, key=lambda a: a.started)
        for look in range(CAME_BACK_LOOKS):
            if look:
                await asyncio.sleep(LOOK_AGAIN_S)
            async with attempt.lock:  # let go between looks: the app's own question goes through
                if attempt.choosing_until is None:
                    break
                if self._clock() - attempt.looked_at >= LOOK_AGAIN_S:
                    await self._look_for_repositories(attempt)
        return attempt

    async def _look_for_repositories(self, attempt: Attempt) -> None:
        """Ask GitHub whether a repository was chosen since; if so, the sign-in is complete."""
        if self._app is None:
            return
        attempt.looked_at = self._clock()
        try:
            installed = await app_installed(await self.access_token(), self._http)
        except BrainError:  # signed out meanwhile, or GitHub is out of reach
            return
        if installed and attempt.choosing_until is not None:
            self._stop_looking(attempt)
            attempt.install_url = None
            attempt.message = _signed_in(attempt.login)

    def _stop_looking(self, attempt: Attempt) -> None:
        attempt.choosing_until = None
        attempt.finished_at = self._clock()

    async def _poll_browser(self, attempt: Attempt) -> None:
        now = self._clock()
        if attempt.status == "pending":
            if attempt.epoch != self._epoch:
                self._fail(attempt, _CANCELLED)
            elif attempt.state and now >= attempt.expires_at:  # a closed tab says nothing
                self._fail(attempt, _EXPIRED)
        elif attempt.choosing_until is not None and now >= attempt.next_poll_at:
            attempt.next_poll_at = now + CHOOSE_INTERVAL_S
            if now >= attempt.choosing_until:
                self._stop_looking(attempt)
            else:
                await self._look_for_repositories(attempt)

    # ---------- signing in with a code ----------

    async def start(self, *, background: bool = False) -> Attempt:
        """Start a GitHub device-flow sign-in. Never returns or logs ``device_code``."""
        self._forget_stale()
        self._make_room()
        epoch = self._epoch
        try:
            response = await self._http.post(
                DEVICE_CODE_URL,
                # A GitHub App has no scopes: its permissions are set at GitHub.
                data={"client_id": self._client_id, **({} if self._app else {"scope": SCOPE})},
                headers={"Accept": "application/json"},
            )
        except httpx2.TimeoutException as exc:
            msg = "GitHub did not answer in time to start signing in. Try again."
            raise SignInError(msg) from exc
        except httpx2.HTTPError as exc:
            log.warning("github device start unreachable", extra={"error": type(exc).__name__})
            msg = "Could not reach GitHub to start signing in. Check the connection."
            raise SignInError(msg) from exc

        self._no_answer_to_start(response)
        body = _json(response)
        error = _oauth_error(body)
        if response.status_code != httpx2.codes.OK or error is not None:
            log.warning(
                "github device start refused",
                extra={"status": response.status_code, "error": error},
            )
            if error in ("device_flow_disabled", "unauthorized_client"):
                msg = "GitHub Device Flow is not enabled for this OAuth app."
                raise SignInError(APP_REFUSED if self._app else msg)
            if error in ("incorrect_client_credentials", "invalid_client") or (
                response.status_code == httpx2.codes.NOT_FOUND
            ):
                msg = "GitHub did not accept the configured OAuth client ID."
                raise SignInError(APP_REFUSED if self._app else msg)
            msg = f"GitHub refused to start sign-in ({error or response.status_code})."
            raise SignInError(msg)

        device_code = body.get("device_code")
        user_code = body.get("user_code")
        verification_url = body.get("verification_uri")
        expires_in = body.get("expires_in")
        interval = body.get("interval", DEFAULT_INTERVAL_S)
        if (
            not isinstance(device_code, str)
            or not device_code
            or not isinstance(user_code, str)
            or not user_code
            or verification_url != VERIFICATION_URL
            or not _positive_int(expires_in)
            or not _positive_int(interval)
        ):
            msg = "GitHub returned an incomplete device-flow response. Try again."
            raise SignInError(msg)

        if epoch != self._epoch:
            msg = "Sign-in was cancelled."
            raise SignInError(msg)
        self._make_room()
        started = self._clock()
        attempt = Attempt(
            id=secrets.token_urlsafe(16),
            client_id=self._client_id,
            device_code=device_code,
            user_code=user_code,
            verification_url=VERIFICATION_URL,
            interval=max(1, interval),
            expires_in=expires_in,
            started=started,
            expires_at=started + expires_in,
            next_poll_at=started,
            epoch=epoch,
        )
        self._attempts[attempt.id] = attempt
        if background:
            attempt.next_poll_at = started + interval
            task = asyncio.create_task(self._follow(attempt))
            self._poll_tasks[attempt.id] = task
            task.add_done_callback(lambda _: self._poll_tasks.pop(attempt.id, None))
        return attempt

    @staticmethod
    def _no_answer_to_start(response: httpx2.Response) -> None:
        """Raises when GitHub is busy or down, or something else answered in its place."""
        if _rate_limited(response):
            msg = "GitHub is busy right now. Try again in a few minutes."
            raise ThrottledError(msg)
        if response.status_code == httpx2.codes.NOT_FOUND:
            return  # GitHub's answer to a client ID it does not know, whatever its form
        if away := trouble("GitHub", response, "so the sign-in could not start"):
            log.warning("github device start got no answer", extra={"status": response.status_code})
            raise SignInError(away)

    async def _follow(self, attempt: Attempt) -> None:
        while attempt.status == "pending":
            next_check = min(attempt.next_poll_at, attempt.expires_at)
            await asyncio.sleep(max(0, next_check - self._clock()))
            if await self.poll(attempt.id) is None:
                return

    async def close(self) -> None:
        tasks = tuple(self._poll_tasks.values())
        self.cancel_pending()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def poll(self, login_id: str) -> Attempt | None:
        """Advance a pending device-flow sign-in, honoring intervals, expiry, and sign-out."""
        self._forget_stale()
        attempt = self._attempts.get(login_id)
        if attempt is None:
            return None
        async with attempt.lock:
            if attempt.flow == "browser":
                await self._poll_browser(attempt)
                return attempt
            if attempt.status != "pending":
                return attempt
            try:
                await self._poll_once(attempt)
            except SignInError as exc:
                self._fail(attempt, str(exc))
            return attempt

    async def _poll_once(self, attempt: Attempt) -> None:
        if attempt.epoch != self._epoch:
            msg = "Sign-in was cancelled."
            raise SignInError(msg)
        now = self._clock()
        if now >= attempt.expires_at:
            raise SignInError(_EXPIRED)
        if now < attempt.next_poll_at:
            return

        try:
            response = await self._http.post(
                TOKEN_URL,
                data={
                    "client_id": attempt.client_id,
                    "device_code": attempt.device_code,
                    "grant_type": GRANT_TYPE_DEVICE,
                },
                headers={"Accept": "application/json"},
            )
        except httpx2.HTTPError as exc:
            log.warning("github device poll unreachable", extra={"error": type(exc).__name__})
            attempt.consecutive_errors += 1
            attempt.next_poll_at = self._clock() + attempt.interval
            if attempt.consecutive_errors >= MAX_CONSECUTIVE_ERRORS:
                msg = "Could not reach GitHub to finish signing in. Check the connection."
                raise SignInError(msg) from exc
            return

        if _rate_limited(response):
            msg = "GitHub is busy right now, so nothing was connected. Try again in a few minutes."
            raise SignInError(msg)

        if away := trouble("GitHub", response, "so nothing was connected"):
            attempt.consecutive_errors += 1
            attempt.next_poll_at = self._clock() + attempt.interval
            if attempt.consecutive_errors >= MAX_CONSECUTIVE_ERRORS:
                raise SignInError(away)
            return

        attempt.consecutive_errors = 0
        body = _json(response)
        error = _oauth_error(body)
        if error is not None or response.status_code != httpx2.codes.OK:
            self._handle_poll_error(attempt, error, response.status_code, body)
            return

        await self._complete(attempt, body)

    def _handle_poll_error(
        self, attempt: Attempt, error: str | None, status_code: int, body: dict[str, Any]
    ) -> None:
        if error == "authorization_pending":
            attempt.next_poll_at = self._clock() + attempt.interval
            return
        if error == "slow_down":
            raw_interval = body.get("interval")
            if _positive_int(raw_interval) and raw_interval > attempt.interval:
                attempt.interval = raw_interval
            else:
                attempt.interval += 5
            attempt.next_poll_at = self._clock() + attempt.interval
            return
        app_refused = {
            "device_flow_disabled": "GitHub Device Flow is not enabled for this OAuth app.",
            "incorrect_client_credentials": "GitHub did not accept the configured OAuth client ID.",
            "unauthorized_client": "GitHub did not accept the configured OAuth client ID.",
            "invalid_client": "GitHub did not accept the configured OAuth client ID.",
        }
        if error in app_refused:
            raise SignInError(APP_REFUSED if self._app else app_refused[error])
        messages = {
            "expired_token": _EXPIRED,
            "access_denied": _CANCELLED,
        }
        if error in messages:
            raise SignInError(messages[error])
        code = error or str(status_code)
        msg = f"GitHub sign-in failed ({code}). Nothing was connected."
        raise SignInError(msg)

    async def _complete(self, attempt: Attempt, body: dict[str, Any]) -> None:
        access_token = body.get("access_token")
        if not isinstance(access_token, str) or not access_token:
            msg = "GitHub's sign-in reply had no access token. Try again."
            raise SignInError(msg)

        expires_at = _optional_expiry(body.get("expires_in"), self._now(), "expiry")
        refresh_token = _optional_refresh(body.get("refresh_token"))
        refresh_expires_at = _optional_expiry(
            body.get("refresh_token_expires_in"), self._now(), "refresh token expiry"
        )

        try:
            login = await github_login(access_token, http_client=self._http)
        except AuthError as exc:
            msg = "GitHub rejected the new token, so nothing was connected."
            raise SignInError(msg) from exc
        except RateLimitError as exc:
            msg = "GitHub rate-limited identity verification. Try again shortly."
            raise SignInError(msg) from exc
        except BrainError as exc:
            msg = "Could not verify your GitHub account, so nothing was connected."
            raise SignInError(msg) from exc

        install_url = None
        if self._app and await app_installed(access_token, self._http) is False:
            install_url = self._app.install_url
        scopes = _parse_scopes(body.get("scope"))
        async with (
            self._renewing,
            held(self._store.lock_path("github-renewal"), provider=PROVIDER, label="GitHub"),
        ):
            if attempt.status != "pending" or attempt.epoch != self._epoch:
                msg = "Sign-in was cancelled."
                raise SignInError(msg)
            credential = GitHubCredential(
                client_id=attempt.client_id,
                login=login,
                access_token=SecretStr(access_token),
                refresh_token=refresh_token,
                scopes=scopes,
                expires_at=expires_at,
                refresh_expires_at=refresh_expires_at,
                flow=attempt.flow,
            )
            self._store.connect(
                PROVIDER,
                credential,
                label=login,
                scopes=list(scopes) if scopes else None,
            )
            attempt.status = "connected"
            attempt.login = login
            attempt.message = _signed_in(login)
            attempt.finished_at = self._clock()
            if self._app and install_url is not None:
                attempt.message += f" {self._app.choose_repositories}"
                attempt.install_url = install_url
                if attempt.flow == "browser":
                    attempt.choosing_until = attempt.finished_at + CHOOSE_TTL_S
            attempt.device_code = attempt.verifier = ""
            self._on_change()

    def _fail(self, attempt: Attempt, message: str) -> Attempt:
        attempt.status = "failed"
        attempt.message = message
        attempt.finished_at = self._clock()
        attempt.device_code = attempt.state = attempt.verifier = ""
        return attempt

    def cancel_pending(self) -> None:
        """Invalidate all in-flight/pending sign-in attempts so stale polls cannot reconnect."""
        self._epoch += 1
        for attempt in self._attempts.values():
            if attempt.status == "pending":
                self.cancel(attempt.id)
            elif attempt.choosing_until is not None:  # signed out before choosing repositories
                attempt.choosing_until = attempt.install_url = None
                self._fail(attempt, _CANCEL_SAID)

    def cancel(self, login_id: str) -> Attempt | None:
        attempt = self._attempts.get(login_id)
        if attempt is None:
            return None
        if attempt.choosing_until is not None:
            self._stop_looking(attempt)  # signed in already: repositories can wait
        if attempt.status != "pending":
            return attempt
        self._fail(attempt, _CANCEL_SAID)
        task = self._poll_tasks.get(login_id)
        if task is not None:
            task.cancel()
        return attempt

    def _forget_stale(self) -> None:
        now = self._clock()
        drop = []
        for login_id, attempt in self._attempts.items():
            if attempt.choosing_until is not None:
                if now - attempt.choosing_until >= TERMINAL_TTL_S:
                    drop.append(login_id)
            elif attempt.finished_at is not None:
                if now - attempt.finished_at >= TERMINAL_TTL_S:
                    drop.append(login_id)
            elif now - attempt.expires_at >= TERMINAL_TTL_S:
                drop.append(login_id)
        for login_id in drop:
            del self._attempts[login_id]

    def _make_room(self) -> None:
        if len(self._attempts) < MAX_ATTEMPTS:
            return
        now = self._clock()
        evictable = sorted(
            (
                (a.finished_at or a.expires_at, login_id)
                for login_id, a in self._attempts.items()
                if a.status != "pending" or now >= a.expires_at
            ),
            key=lambda item: item[0],
        )
        for _ts, login_id in evictable:
            del self._attempts[login_id]
            if len(self._attempts) < MAX_ATTEMPTS:
                return
        msg = "Too many GitHub sign-ins are in progress. Try again shortly."
        raise ThrottledError(msg)

    # ---------- staying signed in ----------

    def credential(self) -> GitHubCredential | None:
        credential = self._store.credential(PROVIDER)
        return credential if isinstance(credential, GitHubCredential) else None

    def app(self) -> GitHubApp | None:
        """Enzo's GitHub App, when the current sign-in was made with it."""
        credential = self.credential()
        if self._app is None or credential is None:
            return None
        return self._app if credential.client_id == self._app.client_id else None

    async def access_token(self, *, renew: bool = False) -> str:
        """A valid access token, renewed before expiry with serialized vault rotation."""
        credential = await self._access_credential(renew=renew)
        return credential.access_token.get_secret_value()

    async def _access_credential(
        self, *, renew: bool = False, expected: GitHubCredential | None = None
    ) -> GitHubCredential:
        async with self._renewing:
            credential = self._signed_in(expected)
            if not renew and self._fresh(credential):
                return credential
            async with held(
                self._store.lock_path("github-renewal"), provider=PROVIDER, label="GitHub"
            ):
                credential = self._signed_in(expected)
                if not renew and self._fresh(credential):
                    return credential
                if credential.refresh_token is None:
                    if self._expired(credential):
                        self._end()
                        raise AuthError(SIGN_IN_AGAIN, provider=PROVIDER, model="")
                    return credential
                if credential.flow == "browser" and self._secret_for(credential) is None:
                    # Kept: a copy of Enzo with the secret can still renew it (ADR 0127).
                    if self._expired(credential) or renew:
                        raise AuthError(CANNOT_RENEW, provider=PROVIDER, model="")
                    return credential
                return await self._renew(credential, credential.refresh_token)

    def _secret_for(self, credential: GitHubCredential) -> SecretStr | None:
        """The client secret of the app that signed the user in, when this copy has it."""
        if self._app is None or credential.client_id != self._app.client_id:
            return None
        return self._app.client_secret

    def _signed_in(self, expected: GitHubCredential | None = None) -> GitHubCredential:
        credential = self.credential()
        if expected is not None and credential != expected:
            msg = "The GitHub connection changed while checking it. Check again."
            raise AuthError(msg, provider=PROVIDER, model="")
        if credential is None:
            raise AuthError(SIGN_IN_AGAIN, provider=PROVIDER, model="")
        return credential

    def _fresh(self, credential: GitHubCredential) -> bool:
        if credential.expires_at is None:
            return True
        return credential.expires_at - self._now() > REFRESH_MARGIN

    def _expired(self, credential: GitHubCredential) -> bool:
        if credential.expires_at is None:
            return False
        return credential.expires_at <= self._now()

    async def _renew(
        self, credential: GitHubCredential, refresh_token: SecretStr
    ) -> GitHubCredential:
        ctx = {"provider": PROVIDER, "model": ""}
        secret = self._secret_for(credential) if credential.flow == "browser" else None
        try:
            response = await self._http.post(
                TOKEN_URL,
                data={
                    "client_id": credential.client_id,
                    "grant_type": "refresh_token",
                    "refresh_token": refresh_token.get_secret_value(),
                    **({"client_secret": secret.get_secret_value()} if secret else {}),
                },
                headers={"Accept": "application/json"},
            )
        except httpx2.TimeoutException as exc:
            msg = "GitHub did not answer in time while renewing the sign-in"
            raise ProviderTimeoutError(msg, **ctx) from exc
        except httpx2.HTTPError as exc:
            msg = "Could not reach GitHub to renew the sign-in"
            raise ProviderConnectionError(msg, **ctx) from exc

        if _rate_limited(response):
            msg = (
                "GitHub is busy right now, so Enzo could not renew the sign-in. Try again in a few "
                "minutes."
            )
            raise RateLimitError(msg, **ctx)
        if away := renewal_trouble("GitHub", response, PROVIDER):
            log.warning("github renewal got no answer", extra={"status": response.status_code})
            raise away

        body = _json(response)
        error = _oauth_error(body)
        if response.status_code == httpx2.codes.OK and error is None:
            access_token = body.get("access_token")
            if not isinstance(access_token, str) or not access_token:
                msg = "GitHub's renewal reply was incomplete"
                raise ProviderServerError(msg, **ctx)
            update: dict[str, Any] = {"access_token": SecretStr(access_token)}
            if _positive_int(body.get("expires_in")):
                update["expires_at"] = self._now() + timedelta(seconds=body["expires_in"])
            if isinstance(body.get("refresh_token"), str) and body["refresh_token"]:
                update["refresh_token"] = SecretStr(body["refresh_token"])
            if _positive_int(body.get("refresh_token_expires_in")):
                update["refresh_expires_at"] = self._now() + timedelta(
                    seconds=body["refresh_token_expires_in"]
                )
            if isinstance(body.get("scope"), str) and body["scope"].strip():
                update["scopes"] = _parse_scopes(body["scope"])
            renewed = credential.model_copy(update=update)
            self._signed_in(credential)
            self._store.replace(PROVIDER, renewed)
            return renewed

        log.warning(
            "github renewal refused",
            extra={"status": response.status_code, "error": error},
        )
        if secret is not None and error in _APP_ERRORS:
            # GitHub refused Enzo's secret, not the user: after an update the sign-in works again.
            raise AuthError(SECRET_REFUSED, **ctx)
        if error in UNUSABLE_REFRESH or response.status_code in (
            httpx2.codes.UNAUTHORIZED,
            httpx2.codes.FORBIDDEN,
        ):
            self._signed_in(credential)
            self._end()
            raise AuthError(SIGN_IN_AGAIN, **ctx)
        msg = f"GitHub refused to renew the sign-in ({error or response.status_code})"
        raise AuthError(msg, **ctx)

    async def check(self) -> str:
        """Spec §8.2/§8.4 check, in a sentence: whose account, and whether Enzo reaches anything."""
        login = await self._check_login()
        connected = f"Connected to GitHub as {login}."
        app = self.app()
        if app is None or await app_installed(await self.access_token(), self._http) is not False:
            return connected
        return f"{connected} {app.choose_repositories}. GitHub's page: {app.install_url}"

    async def _check_login(self) -> str:
        before = self.credential()
        checked = await self._access_credential()
        try:
            return await github_login(
                checked.access_token.get_secret_value(), http_client=self._http
            )
        except AuthError:
            if before == checked and checked.refresh_token is not None:
                checked = await self._access_credential(renew=True, expected=checked)
                try:
                    return await github_login(
                        checked.access_token.get_secret_value(), http_client=self._http
                    )
                except AuthError:
                    pass
        async with (
            self._renewing,
            held(self._store.lock_path("github-renewal"), provider=PROVIDER, label="GitHub"),
        ):
            self._signed_in(checked)
            self._end()
        raise AuthError(SIGN_IN_AGAIN, provider=PROVIDER, model="") from None

    def _end(self) -> None:
        self._store.disconnect(PROVIDER)
        self._on_change()

    async def sign_out(self) -> Revocation:
        """End Enzo's access at GitHub, then forget the tokens here whatever it said. Holds the
        renewal lock, so no renewal swaps the token meanwhile. A sign-in begun before this is done
        is cancelled: GitHub ends the app's newest token too."""
        self.cancel_pending()
        async with (
            self._renewing,
            held(self._store.lock_path("github-renewal"), provider=PROVIDER, label="GitHub"),
        ):
            result = await self._end_access()
            self.cancel_pending()
            self._store.disconnect(PROVIDER)
        return result

    async def _end_access(self) -> Revocation:
        """It takes the client secret and a token that works, so one that ran out is renewed first.
        GitHub's page doesn't say how it answers for a token that was ended already, so after a
        refusal GitHub is asked about the token itself."""
        credential = self.credential()
        secret = self._secret_for(credential) if credential else None
        if credential and secret and credential.refresh_token and self._expired(credential):
            try:
                credential = await self._renew(credential, credential.refresh_token)
            except AuthError:
                gone = self.credential() is None  # GitHub said so, and the renewal forgot it
                return _not_asked(
                    Revocation("already_ended") if gone else Revocation("not_confirmed", "refused")
                )
            except BrainError:
                return _not_asked(Revocation("not_confirmed", "unavailable"))
        dead = False

        async def ask() -> httpx2.Response | None:
            nonlocal dead
            if credential is None or secret is None:
                return None
            token = credential.access_token.get_secret_value()
            app = credential.client_id, secret.get_secret_value()
            response = await end_app_access(self._http, app, token)
            if response.is_client_error:
                dead = await token_refused(self._http, token)
            return response

        return await revoke(ask, log=log, what="github", already_ended=lambda _response: dead)


def _not_asked(result: Revocation) -> Revocation:
    """Renewing already said how the sign-out goes."""
    log.info(
        "github sign-out",
        extra={"remote_sign_out": result.outcome, "failure": result.failure},
    )
    return result


def _signed_in(login: str) -> str:
    return f"Signed in to GitHub as {login}."


def _positive_int(value: object) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _optional_expiry(value: object, now: datetime, name: str) -> datetime | None:
    if value is None:
        return None
    if not _positive_int(value):
        msg = f"GitHub's sign-in reply had an invalid {name}."
        raise SignInError(msg)
    return now + timedelta(seconds=value)


def _optional_refresh(value: object) -> SecretStr | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value:
        msg = "GitHub's sign-in reply had an invalid refresh token."
        raise SignInError(msg)
    return SecretStr(value)


def _parse_scopes(raw: object) -> tuple[str, ...]:
    if not isinstance(raw, str):
        return ()
    return tuple(sorted({s for s in re.split(r"[\s,]+", raw.strip()) if s}))


def _json(response: httpx2.Response) -> dict[str, Any]:
    try:
        body = response.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def _oauth_error(body: dict[str, Any]) -> str | None:
    error = body.get("error")
    return _code(error) if isinstance(error, str) else None


def _code(value: str) -> str:
    """Error codes come from outside: keep only safe characters, never free text."""
    return re.sub(r"[^a-z0-9_.-]", "", value.lower())[:64] or "unknown"


def _rate_limited(response: httpx2.Response) -> bool:
    return response.status_code == httpx2.codes.TOO_MANY_REQUESTS or (
        response.status_code == httpx2.codes.FORBIDDEN
        and (
            response.headers.get("x-ratelimit-remaining") == "0"
            or "retry-after" in response.headers
        )
    )
