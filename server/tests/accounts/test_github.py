"""GitHub OAuth device flow, identity check, vault storage, rotation, and sign-out (ADR 0073)."""

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx2
import pytest
from pydantic import SecretStr

from enzo.accounts.github import (
    MAX_ATTEMPTS,
    SIGN_IN_AGAIN,
    GitHubSignIn,
    SignInError,
    ThrottledError,
)
from enzo.accounts.revoke import Revocation
from enzo.accounts.service import AccountsService
from enzo.accounts.store import ApiKeyCredential, CredentialStore, GitHubCredential
from enzo.brain.config import BrainConfig, load_config
from enzo.brain.errors import AuthError, ProviderConnectionError, ProviderServerError
from enzo.gateway.connections import SERVICES
from tests.accounts.vaults import file_store
from tests.connectors.fake_github_oauth import (
    FakeClock,
    FakeGitHubOAuth,
    refresh_requests,
    token_poll_requests,
)
from tests.fakes import fake_key


async def accept(_cfg: BrainConfig, _key: str) -> None:
    return None


def make_sign_in(
    tmp_path: Path,
    fake: FakeGitHubOAuth,
    *,
    clock: FakeClock | None = None,
    now_fn: list[datetime] | None = None,
) -> tuple[GitHubSignIn, CredentialStore, list[str], FakeClock]:
    store = file_store(tmp_path)
    changes: list[str] = []
    clk = clock or FakeClock()
    current = now_fn or [datetime(2026, 12, 7, 12, 0, tzinfo=UTC)]
    sign_in = GitHubSignIn(
        store,
        fake.client_id,
        fake.client(),
        on_change=lambda: changes.append("github"),
        clock=clk.monotonic,
        now=lambda: current[0],
    )
    return sign_in, store, changes, clk


async def test_device_flow_validates_identity_and_stores_tokens_only_in_vault(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    fake = FakeGitHubOAuth(login="ada")
    sign_in, store, changes, _ = make_sign_in(tmp_path, fake)

    attempt = await sign_in.start()
    assert attempt.verification_url == "https://github.com/login/device"
    assert attempt.user_code.startswith("WDJB-")
    assert (attempt.interval, attempt.expires_in) == (5, 900)
    device_code = attempt.device_code
    assert fake.requests[0] == (
        "POST",
        "/login/device/code",
        {"client_id": fake.client_id, "scope": "repo"},
    )

    pending = await sign_in.poll(attempt.id)
    assert pending is not None
    assert (pending.status, pending.message) == ("pending", None)
    assert changes == []

    fake.approve_latest()
    # Still within 5s interval: poll is suppressed without advancing clock.
    still_pending = await sign_in.poll(attempt.id)
    assert still_pending is not None
    assert still_pending.status == "pending"

    # Advance monotonic clock past interval: hits GitHub, validates GET /user, saves to vault.
    sign_in._clock = lambda: 105.0
    connected = await sign_in.poll(attempt.id)
    assert connected is not None
    assert (connected.status, connected.message) == ("connected", "Signed in to GitHub as ada.")

    cred = sign_in.credential()
    assert isinstance(cred, GitHubCredential)
    assert (cred.method, cred.login, cred.client_id) == ("github", "ada", fake.client_id)
    assert cred.scopes == ("repo",)
    assert cred.refresh_token is not None
    assert cred.expires_at is not None

    conn = store.connections()["github"]
    assert (conn.method, conn.label, conn.scopes) == ("github", "ada", ("repo",))
    assert changes == ["github"]

    index = (tmp_path / "connections.json").read_text()
    for secret in (
        device_code,
        cred.access_token.get_secret_value(),
        cred.refresh_token.get_secret_value(),
    ):
        assert secret not in index
        assert secret not in caplog.text


async def test_identity_validation_failure_stores_nothing(tmp_path: Path) -> None:
    fake = FakeGitHubOAuth()
    fake.user_status = 401
    sign_in, store, changes, _ = make_sign_in(tmp_path, fake)
    attempt = await sign_in.start()
    fake.approve_latest()
    done = await sign_in.poll(attempt.id)
    assert done is not None
    assert done.status == "failed"
    assert "rejected" in (done.message or "")
    assert "github" not in store.connections()
    assert sign_in.credential() is None
    assert changes == []


@pytest.mark.parametrize("replace_with_pat", [True, False])
async def test_rejected_check_cannot_disconnect_a_replacement(
    tmp_path: Path, replace_with_pat: bool
) -> None:
    fake = FakeGitHubOAuth()
    fake.issue_refresh = not replace_with_pat
    sign_in, store, _, _ = make_sign_in(tmp_path, fake)
    attempt = await sign_in.start()
    fake.approve_latest()
    await sign_in.poll(attempt.id)
    old_token = await sign_in.access_token()
    requested, release = asyncio.Event(), asyncio.Event()

    async def delay_old_check(request: httpx2.Request) -> httpx2.Response:
        if request.headers.get("authorization") == f"Bearer {old_token}":
            requested.set()
            await release.wait()
            return httpx2.Response(401, json={"message": "The old grant has ended."})
        return fake.handle(request)

    async with httpx2.AsyncClient(transport=httpx2.MockTransport(delay_old_check)) as http:
        sign_in._http = http
        checking = asyncio.create_task(sign_in.check())
        try:
            await asyncio.wait_for(requested.wait(), timeout=2)
            if replace_with_pat:
                await sign_in.sign_out()
                store.connect("github", ApiKeyCredential(api_key=SecretStr(fake_key("github"))))
            else:
                second = await sign_in.start()
                fake.approve_latest()
                completed = await sign_in.poll(second.id)
                assert completed is not None
                assert completed.status == "connected"
            replacement = store.credential("github")
            assert replacement is not None
        finally:
            release.set()
        with pytest.raises(AuthError):
            await checking
    assert store.credential("github") == replacement
    assert fake.refreshes == 0


async def test_denial_and_safe_provider_errors(tmp_path: Path) -> None:
    fake = FakeGitHubOAuth()
    sign_in, store, changes, _ = make_sign_in(tmp_path, fake)
    attempt = await sign_in.start()
    fake.deny_latest()
    done = await sign_in.poll(attempt.id)
    assert done is not None
    assert (done.status, done.message) == (
        "failed",
        "The GitHub sign-in was cancelled, so nothing was connected.",
    )
    assert "github" not in store.connections()
    assert changes == []

    # Polling again after terminal state does not hit GitHub again.
    before_calls = len(fake.requests)
    again = await sign_in.poll(attempt.id)
    assert again is done
    assert len(fake.requests) == before_calls

    # Sanitizes arbitrary error codes from outside.
    fake2 = FakeGitHubOAuth()
    sign_in2, _, _, _ = make_sign_in(tmp_path / "b", fake2)
    attempt2 = await sign_in2.start()
    body = {"error": "weird_err<script>alert(1)</script>"}
    sign_in2._http = httpx2.AsyncClient(
        transport=httpx2.MockTransport(lambda _r: httpx2.Response(200, json=body))
    )
    done2 = await sign_in2.poll(attempt2.id)
    assert done2 is not None
    assert (
        done2.message
        == "GitHub sign-in failed (weird_errscriptalert1script). Nothing was connected."
    )


async def test_monotonic_expiry_and_provider_expired_token(tmp_path: Path) -> None:
    fake = FakeGitHubOAuth()
    clock = FakeClock(100.0)
    sign_in, store, _, _ = make_sign_in(tmp_path, fake, clock=clock)
    attempt = await sign_in.start()
    clock.advance(attempt.expires_in)  # monotonic clock reaches expiry
    before = len(token_poll_requests(fake))
    expired = await sign_in.poll(attempt.id)
    assert expired is not None
    assert expired.status == "failed"
    assert "expired" in (expired.message or "")
    assert len(token_poll_requests(fake)) == before  # did not even hit GitHub
    assert "github" not in store.connections()

    # Provider-side expired_token error also fails cleanly.
    attempt2 = await sign_in.start()
    fake.expire_latest()
    expired2 = await sign_in.poll(attempt2.id)
    assert expired2 is not None
    assert expired2.status == "failed"
    assert "expired" in (expired2.message or "")


async def test_interval_and_slow_down_throttling(tmp_path: Path) -> None:
    fake = FakeGitHubOAuth()
    clock = FakeClock(100.0)
    sign_in, _, _, _ = make_sign_in(tmp_path, fake, clock=clock)
    attempt = await sign_in.start()
    session = list(fake.sessions.values())[-1]
    session.slow_down_next = True
    session.slow_down_interval = 12

    # 1st poll triggers slow_down -> interval becomes 12s.
    first = await sign_in.poll(attempt.id)
    assert first is not None
    assert first.status == "pending"
    assert len(token_poll_requests(fake)) == 1

    fake.approve_latest()
    # Advancing only 11s is still throttled locally; GitHub is NOT hit.
    clock.advance(11.0)
    throttled = await sign_in.poll(attempt.id)
    assert throttled is not None
    assert throttled.status == "pending"
    assert len(token_poll_requests(fake)) == 1

    # Advancing the remaining 1s reaches 12s and completes sign-in.
    clock.advance(1.0)
    done = await sign_in.poll(attempt.id)
    assert done is not None
    assert done.status == "connected"
    assert len(token_poll_requests(fake)) == 2

    # slow_down without an explicit interval field increments interval by +5s per RFC 8628.
    attempt2 = await sign_in.start()
    session2 = list(fake.sessions.values())[-1]
    session2.slow_down_next = True
    session2.slow_down_interval = None
    assert await sign_in.poll(attempt2.id) is attempt2
    assert attempt2.interval == 10
    fake.approve_latest()
    clock.advance(9.0)
    throttled2 = await sign_in.poll(attempt2.id)
    assert throttled2 is not None
    assert throttled2.status == "pending"
    clock.advance(1.0)
    done2 = await sign_in.poll(attempt2.id)
    assert done2 is not None
    assert done2.status == "connected"


async def test_bounded_in_memory_auth_state_and_start_throttling(tmp_path: Path) -> None:
    fake = FakeGitHubOAuth()
    clock = FakeClock(100.0)
    sign_in, _, _, _ = make_sign_in(tmp_path, fake, clock=clock)

    attempts = [await sign_in.start() for _ in range(MAX_ATTEMPTS)]
    assert len(sign_in._attempts) == MAX_ATTEMPTS
    with pytest.raises(ThrottledError, match="Too many GitHub sign-ins"):
        await sign_in.start()

    # Completing or expiring an attempt frees capacity for new ones without unbounded growth.
    fake.deny_latest()
    await sign_in.poll(attempts[-1].id)
    replacement = await sign_in.start()
    assert len(sign_in._attempts) == MAX_ATTEMPTS
    assert replacement.id in sign_in._attempts

    # Advancing past expiry + TERMINAL_TTL_S prunes old attempts completely.
    clock.advance(2000.0)
    await sign_in.start()
    assert len(sign_in._attempts) == 1


async def test_start_maps_rate_limit_and_disabled_device_flow(tmp_path: Path) -> None:
    fake = FakeGitHubOAuth()
    fake.start_error = (429, {"error": "rate_limit"})
    sign_in, _, _, _ = make_sign_in(tmp_path, fake)
    with pytest.raises(ThrottledError, match="busy right now"):
        await sign_in.start()

    fake.start_error = (200, {"error": "device_flow_disabled"})
    with pytest.raises(SignInError, match="Device Flow is not enabled"):
        await sign_in.start()


async def test_start_rejects_a_non_github_verification_url(tmp_path: Path) -> None:
    fake = FakeGitHubOAuth()
    fake.start_error = (
        200,
        {
            "verification_uri": "https://example.com/login/device",
            "device_code": "device-fixture",
            "user_code": "ABCD-EFGH",
            "expires_in": 900,
            "interval": 5,
        },
    )
    sign_in, _, _, _ = make_sign_in(tmp_path, fake)
    with pytest.raises(SignInError, match="incomplete device-flow response"):
        await sign_in.start()


async def test_poll_stops_after_http_rate_limit(tmp_path: Path) -> None:
    fake = FakeGitHubOAuth()
    clock = FakeClock(100.0)
    sign_in, _, _, _ = make_sign_in(tmp_path, fake, clock=clock)
    attempt = await sign_in.start()
    fake.poll_status = 429
    assert await sign_in.poll(attempt.id) is attempt
    assert attempt.status == "failed"
    assert "busy right now" in (attempt.message or "")

    request_count = len(fake.requests)
    clock.advance(300)
    await sign_in.poll(attempt.id)
    assert len(fake.requests) == request_count


async def test_rotating_tokens_renew_serialized_before_expiry(tmp_path: Path) -> None:
    fake = FakeGitHubOAuth()
    now_box = [datetime(2026, 12, 7, 12, 0, tzinfo=UTC)]
    sign_in, store, _, _ = make_sign_in(tmp_path, fake, now_fn=now_box)
    attempt = await sign_in.start()
    fake.approve_latest()
    await sign_in.poll(attempt.id)

    first_cred = sign_in.credential()
    assert first_cred is not None
    first_access = await sign_in.access_token()
    assert fake.refreshes == 0

    # Move inside the 2-minute refresh margin (token expires at +28800s = 8h).
    now_box[0] = now_box[0] + timedelta(seconds=28700)
    tokens = await asyncio.gather(*(sign_in.access_token() for _ in range(5)))
    assert fake.refreshes == 1  # five concurrent callers -> one serialized rotation
    assert len(set(tokens)) == 1
    assert tokens[0] != first_access

    rotated_cred = sign_in.credential()
    assert rotated_cred is not None
    assert rotated_cred.refresh_token is not None
    assert first_cred.refresh_token is not None
    assert (
        rotated_cred.refresh_token.get_secret_value() != first_cred.refresh_token.get_secret_value()
    )
    reqs = refresh_requests(fake)
    assert len(reqs) == 1
    assert reqs[0]["client_id"] == fake.client_id
    assert reqs[0]["grant_type"] == "refresh_token"
    assert "client_secret" not in reqs[0]

    # Another process sharing the same vault sees the already-rotated token without re-refreshing.
    peer = GitHubSignIn(store, fake.client_id, fake.client(), now=lambda: now_box[0])
    assert await peer.access_token() == tokens[0]
    assert fake.refreshes == 1


async def test_revoked_refresh_clears_vault_while_outage_preserves_it(tmp_path: Path) -> None:
    fake = FakeGitHubOAuth()
    now_box = [datetime(2026, 12, 7, 12, 0, tzinfo=UTC)]
    sign_in, store, changes, _ = make_sign_in(tmp_path, fake, now_fn=now_box)
    attempt = await sign_in.start()
    fake.approve_latest()
    await sign_in.poll(attempt.id)

    # Outage (503 / ConnectError) preserves stored credentials.
    fake.refresh_status = 503
    with pytest.raises(ProviderServerError):
        await sign_in.access_token(renew=True)
    assert sign_in.credential() is not None
    assert "github" in store.connections()

    real_http = sign_in._http
    sign_in._http = httpx2.AsyncClient(
        transport=httpx2.MockTransport(
            lambda _r: (_ for _ in ()).throw(httpx2.ConnectError("offline"))
        )
    )
    with pytest.raises(ProviderConnectionError):
        await sign_in.access_token(renew=True)
    assert sign_in.credential() is not None

    # Permanent revocation (bad_refresh_token on HTTP 200) disconnects and clears vault.
    sign_in._http = real_http
    fake.refresh_status = None
    fake.revoke_all()
    with pytest.raises(AuthError, match=SIGN_IN_AGAIN):
        await sign_in.access_token(renew=True)
    assert sign_in.credential() is None
    assert "github" not in store.connections()
    assert changes == ["github", "github"]


async def test_sign_out_cancels_stale_polls_and_pat_replacement_works(tmp_path: Path) -> None:
    fake = FakeGitHubOAuth(login="octocat")
    store = file_store(tmp_path)
    accounts = AccountsService(load_config(), store, accept, services=SERVICES)
    sign_in = accounts.enable_github(fake.client_id, fake.client())
    assert sign_in is not None

    # Stale in-flight poll that gets interrupted by sign-out cannot reconnect.
    attempt = await sign_in.start()
    fake.approve_latest()
    polled_during_inflight = False

    def trigger_cancel() -> None:
        nonlocal polled_during_inflight
        if not polled_during_inflight:
            polled_during_inflight = True
            sign_in.cancel_pending()

    fake._on_token_poll = trigger_cancel
    stale_result = await sign_in.poll(attempt.id)
    assert stale_result is not None
    assert stale_result.status == "failed"
    assert "github" not in store.connections()
    assert sign_in.credential() is None
    fake._on_token_poll = None

    # Fresh sign-in succeeds, then sign-out removes locally and returns not_confirmed.
    attempt2 = await sign_in.start()
    fake.approve_latest()
    assert (await sign_in.poll(attempt2.id)) is not None
    assert (await accounts.github_token()) is not None

    # Start another pending sign-in, then sign out -> pending attempt is cancelled too.
    pending_before_sign_out = await sign_in.start()
    out = await accounts.sign_out("github")
    assert out.method == "github"
    assert out.label == "octocat"
    assert out.remote == Revocation("not_confirmed")
    assert "github" not in store.connections()
    fake.approve_latest()
    after_sign_out = await sign_in.poll(pending_before_sign_out.id)
    assert after_sign_out is not None
    assert after_sign_out.status == "failed"
    assert "github" not in store.connections()

    # Reconnect with OAuth, then replace with a PAT.
    attempt3 = await sign_in.start()
    fake.approve_latest()
    await sign_in.poll(attempt3.id)

    pat = fake_key("github")
    services_ok = {"github": SERVICES["github"]}
    # Replace check with a no-op via monkeypatch-free Service copy on a fresh AccountsService?
    # Better: use a small check wrapper on the same store.
    pat_accounts = AccountsService(
        load_config(),
        store,
        accept,
        services={
            "github": type(SERVICES["github"])(
                name="github",
                purpose=SERVICES["github"].purpose,
                tools=SERVICES["github"].tools,
                env_var=SERVICES["github"].env_var,
                check=lambda _k: asyncio.sleep(0),
            )
        },
    )
    pat_accounts.enable_github(fake.client_id, fake.client())
    assert services_ok["github"].name == "github"
    replaced = await pat_accounts.connect_api_key("github", pat)
    assert replaced.replaced is not None
    assert replaced.replaced.method == "github"
    assert replaced.replaced.label == "octocat"
    assert replaced.replaced.remote == Revocation("not_confirmed")
    assert isinstance(store.credential("github"), ApiKeyCredential)
    assert await pat_accounts.github_token() == pat
