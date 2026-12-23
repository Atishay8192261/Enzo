"""Sign in with Google (ADR 0026): the OAuth client, least-privilege consent with PKCE, tokens
only in the vault, renewal, revocation. Google is a fake (tests/connectors/fake_google.py)."""

import asyncio
import json
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx2
import jwt
import pytest
from pydantic import SecretStr

from enzo.accounts.google import (
    ACCESS,
    CALENDAR_WRITE,
    DRIVE_FILE,
    DRIVE_READ,
    GMAIL_READ,
    GMAIL_SEND,
    SIGN_IN_AGAIN,
    ClientFileError,
    GoogleClient,
    GoogleSignIn,
    NoClientError,
    challenge,
    describe_access,
    parse_client,
)
from enzo.accounts.revoke import Revocation
from enzo.accounts.shipped import shipped_google
from enzo.accounts.store import GoogleCredential
from enzo.brain.errors import AuthError, ProviderConnectionError
from tests.accounts.vaults import file_store
from tests.connectors.fake_google import CALLBACK, CLIENT, CLIENT_FILE, ME, FakeGoogle, signed_in


def query(url: str) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}


def test_only_a_desktop_app_client_file_is_taken() -> None:
    assert parse_client(CLIENT_FILE).client_id == CLIENT.client_id
    web = json.dumps({"web": {"client_id": CLIENT.client_id, "client_secret": "x"}})
    with pytest.raises(ClientFileError, match="Desktop app client"):
        parse_client(web)
    with pytest.raises(ClientFileError, match="not the client file"):
        parse_client("{not json")
    odd = json.dumps({"installed": {"client_id": "not-google", "client_secret": "x"}})
    with pytest.raises(ClientFileError, match="does not look like"):
        parse_client(odd)


ID = "123-abc.apps.googleusercontent.com"
SECRET = "GOCSPX-abcdefghijklmnopqrstuv"


@pytest.mark.parametrize(
    "pasted",
    [
        f"{ID} {SECRET}",
        f"{ID}\n{SECRET}",
        f'"{ID}", "{SECRET}"',
        f"  {SECRET}\n{ID}  ",
        f"{ID}{SECRET}",
    ],
)
def test_the_client_id_and_secret_can_be_pasted_alone(pasted: str) -> None:
    client = parse_client(pasted)
    assert client.client_id == ID
    assert client.client_secret is not None
    assert client.client_secret.get_secret_value() == SECRET


@pytest.mark.parametrize(
    ("pasted", "says"),
    [
        ("", "Paste the client file"),
        (SECRET, "only the client secret"),
        (ID, "Add the client secret"),
        ("hello", "client ID doesn't look right"),
        (f"{ID} GOCSPX-x", "client secret doesn't look right"),
        (f"{ID} {SECRET} {SECRET}", "one client ID and one client secret"),
        (f"bad id.apps.googleusercontent.com {SECRET}", "one client ID and one client secret"),
        (f"b@d.apps.googleusercontent.com {SECRET}", "client ID doesn't look right"),
    ],
)
def test_a_wrong_client_id_or_secret_is_said_plainly(pasted: str, says: str) -> None:
    with pytest.raises(ClientFileError, match=says) as raised:
        parse_client(pasted)
    assert SECRET not in str(raised.value)  # a pasted secret never comes back in a message


async def test_no_client_means_no_sign_in(tmp_path: Path) -> None:
    sign_in = GoogleSignIn(file_store(tmp_path), FakeGoogle().client())
    with pytest.raises(NoClientError):
        sign_in.start(CALLBACK)
    configured = GoogleSignIn(file_store(tmp_path / "b"), FakeGoogle().client(), configured=CLIENT)
    assert configured.client() == (CLIENT, "configured")
    configured.start(CALLBACK)  # a configured client (ENZO_GOOGLE_CLIENT_ID) is enough


async def test_consent_asks_for_the_least_with_pkce(tmp_path: Path) -> None:
    sign_in = GoogleSignIn(file_store(tmp_path), FakeGoogle().client())
    await sign_in.set_client(CLIENT_FILE)
    full = sign_in.start(CALLBACK, "full")
    q = query(sign_in.authorize_url(full))
    assert q["scope"].split() == list(ACCESS["full"])
    assert q["code_challenge"] == challenge(full.verifier)
    assert full.verifier not in sign_in.authorize_url(full)  # only its hash leaves
    assert (q["access_type"], q["prompt"], q["redirect_uri"]) == ("offline", "consent", CALLBACK)
    read = query(sign_in.authorize_url(sign_in.start(CALLBACK, "read")))["scope"].split()
    assert GMAIL_SEND not in read
    assert CALENDAR_WRITE not in read
    assert GMAIL_READ in read
    assert not any(s.endswith(("gmail.modify", "/auth/calendar", "mail.google.com/")) for s in read)


async def test_tokens_live_only_in_the_vault(tmp_path: Path) -> None:
    store = file_store(tmp_path)
    changed: list[str] = []
    sign_in = await signed_in(FakeGoogle(), store, on_change=lambda: changed.append("google"))
    credential = sign_in.credential()
    assert isinstance(credential, GoogleCredential)
    index = (tmp_path / "connections.json").read_text()
    assert credential.access_token.get_secret_value() not in index
    assert credential.refresh_token.get_secret_value() not in index
    assert "not-a-secret" not in index  # nor the client's secret
    connection = store.connections()["google"]
    assert (connection.method, connection.label) == ("google", ME)
    assert set(connection.scopes or ()) == set(ACCESS["full"]) - {"openid", "email"}
    assert changed == ["google"]


async def test_the_result_says_what_was_allowed_and_what_was_not(tmp_path: Path) -> None:
    fake = FakeGoogle()
    sign_in = GoogleSignIn(file_store(tmp_path), fake.client())
    await sign_in.set_client(CLIENT_FILE)
    attempt = sign_in.start(CALLBACK)
    back = fake.consent(sign_in.authorize_url(attempt), untick=frozenset({"gmail.send"}))
    done = await sign_in.finish(back)
    assert done is not None
    assert done.message == (
        f"Connected Google as {ME}: Gmail (read, drafts), Google Calendar (read, edit) and Google "
        "Drive (read, save new files). You did not allow: Gmail (send)."
    )
    assert GMAIL_SEND not in sign_in.granted()


def test_what_a_grant_allows_is_said_in_plain_words() -> None:
    assert describe_access(ACCESS["read"]) == (
        "Gmail (read), Google Calendar (read) and Google Drive (read)"
    )
    assert describe_access({DRIVE_READ}) == "Google Drive (read)"
    assert describe_access({GMAIL_SEND, DRIVE_FILE}) == (
        "Gmail (send) and Google Drive (save new files)"
    )
    assert describe_access(set()) == "nothing yet"
    # Reading never brings saving with it; saving is asked for only with full access.
    assert DRIVE_FILE not in ACCESS["read"]
    assert {DRIVE_READ, DRIVE_FILE} <= set(ACCESS["full"])


async def test_a_state_works_once_and_strangers_change_nothing(tmp_path: Path) -> None:
    fake = FakeGoogle()
    sign_in = GoogleSignIn(file_store(tmp_path), fake.client())
    await sign_in.set_client(CLIENT_FILE)
    attempt = sign_in.start(CALLBACK)
    back = fake.consent(sign_in.authorize_url(attempt))
    assert await sign_in.finish({**back, "state": "guessed"}) is None
    assert await sign_in.finish({**back, "state": "\u00e9t\u00e9"}) is None  # not ASCII: no 500
    assert sign_in.credential() is None
    assert (await sign_in.finish(back)) is not None
    assert await sign_in.finish(back) is None  # a replay finds nothing


@pytest.mark.parametrize(
    ("untick", "deny", "said"),
    [
        (frozenset(), True, "cancelled, so nothing was connected"),
        (
            frozenset(
                {
                    "gmail.messages.readonly",
                    "gmail.send",
                    "gmail.drafts.create",
                    "calendar.events",
                    "calendar.calendarlist.readonly",
                    "drive.readonly",
                    "drive.file",
                }
            ),
            False,
            "did not allow Enzo to use Gmail, Calendar or Drive",
        ),
    ],
)
async def test_nothing_connects_without_consent(
    tmp_path: Path, untick: frozenset[str], deny: bool, said: str
) -> None:
    fake = FakeGoogle()
    sign_in = GoogleSignIn(file_store(tmp_path), fake.client())
    await sign_in.set_client(CLIENT_FILE)
    attempt = sign_in.start(CALLBACK)
    done = await sign_in.finish(
        fake.consent(sign_in.authorize_url(attempt), untick=untick, deny=deny)
    )
    assert done is not None
    assert done.status == "failed"
    assert said in (done.message or "")
    assert sign_in.credential() is None


async def test_the_id_token_must_be_for_this_client_and_attempt(tmp_path: Path) -> None:
    sign_in = GoogleSignIn(file_store(tmp_path), FakeGoogle().client())
    await sign_in.set_client(CLIENT_FILE)
    attempt = sign_in.start(CALLBACK)
    claims = {
        "iss": "https://accounts.google.com",
        "aud": CLIENT.client_id,
        "sub": "1",
        "nonce": attempt.nonce,
        "exp": 4_000_000_000,
    }
    key = b"k" * 32
    assert sign_in._identity(jwt.encode(claims, key, algorithm="HS256"), attempt)["sub"] == "1"
    for wrong in ({"aud": "other.apps.googleusercontent.com"}, {"nonce": "x"}, {"iss": "evil"}):
        token = jwt.encode({**claims, **wrong}, key, algorithm="HS256")
        with pytest.raises(Exception, match="nothing was connected"):
            sign_in._identity(token, attempt)


async def test_tokens_renew_before_they_expire_one_at_a_time(tmp_path: Path) -> None:
    fake = FakeGoogle()
    store = file_store(tmp_path)
    sign_in = await signed_in(fake, store)
    first = await sign_in.access_token()
    assert fake.refreshes == 0  # fresh: used as is
    later = datetime.now(UTC) + timedelta(minutes=58, seconds=30)  # inside the 2-minute margin
    sign_in._now = lambda: later
    tokens = await asyncio.gather(*(sign_in.access_token() for _ in range(5)))
    assert fake.refreshes == 1  # five callers, one renewal
    assert len(set(tokens)) == 1
    assert tokens[0] != first
    assert fake.scopes_of(tokens[0]) == fake.scopes_of(first)


async def test_a_sign_in_waits_for_a_renewal_in_flight(tmp_path: Path) -> None:
    """A renewal that answers after a new sign-in must not store the old token over it."""
    fake = FakeGoogle()
    sign_in = GoogleSignIn(file_store(tmp_path), fake.client())
    await sign_in.set_client(CLIENT_FILE)
    attempt = sign_in.start(CALLBACK)
    back = fake.consent(sign_in.authorize_url(attempt))
    async with sign_in._renewing:  # a renewal is on its way to Google
        finishing = asyncio.create_task(sign_in.finish(back))
        await asyncio.sleep(0.1)
        assert not finishing.done()
        assert sign_in.credential() is None  # nothing stored under the renewal
    assert await finishing is attempt
    assert sign_in.credential() is not None


async def test_revoked_access_ends_the_sign_in(tmp_path: Path) -> None:
    fake = FakeGoogle()
    store = file_store(tmp_path)
    changed: list[str] = []
    sign_in = await signed_in(fake, store, on_change=lambda: changed.append("x"))
    fake.revoke_all()  # removed in the user's Google Account
    with pytest.raises(AuthError) as caught:
        await sign_in.access_token(renew=True)
    assert str(caught.value) == SIGN_IN_AGAIN
    assert "google" not in store.connections()
    assert sign_in.credential() is None  # tokens forgotten
    assert changed == ["x", "x"]  # connected, then ended: the tools follow both


async def test_google_unreachable_erases_nothing(tmp_path: Path) -> None:
    fake = FakeGoogle()
    store = file_store(tmp_path)
    sign_in = await signed_in(fake, store)

    def down(_request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("offline")

    sign_in._http = httpx2.AsyncClient(transport=httpx2.MockTransport(down))
    with pytest.raises(ProviderConnectionError):
        await sign_in.access_token(renew=True)
    assert sign_in.credential() is not None
    assert "google" in store.connections()


async def test_sign_out_revokes_at_google(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr("enzo.accounts.revoke.BACKOFF_S", (0.0, 0.0))
    caplog.set_level(logging.INFO, logger="enzo.accounts")
    fake = FakeGoogle()
    store = file_store(tmp_path)
    sign_in = await signed_in(fake, store)
    credential = sign_in.credential()
    assert credential is not None
    assert await sign_in.sign_out() == Revocation("confirmed")
    assert fake._grants[0].revoked
    assert "google" not in store.connections()  # forgotten here
    with pytest.raises(AuthError):
        await sign_in.access_token(renew=True)
    (line,) = [r for r in caplog.records if r.getMessage() == "google sign-out"]
    assert line.__dict__["remote_sign_out"] == "confirmed"
    for secret in (credential.refresh_token, credential.access_token):
        assert secret.get_secret_value() not in caplog.text

    down = FakeGoogle(revoke_answers=503)
    other = await signed_in(down, file_store(tmp_path / "b"))
    assert await other.sign_out() == Revocation("not_confirmed", "unavailable")
    assert [p for _host, p in down.requests].count("/revoke") == 3  # retried, then given up
    assert other.credential() is None  # forgotten here anyway: the app says how to end it

    refusing = FakeGoogle(revoke_answers=401)
    third = await signed_in(refusing, file_store(tmp_path / "c"))
    assert await third.sign_out() == Revocation("not_confirmed", "refused")
    assert [p for _host, p in refusing.requests].count("/revoke") == 1


async def test_sign_out_after_access_was_removed_in_the_google_account(tmp_path: Path) -> None:
    fake = FakeGoogle()
    sign_in = await signed_in(fake, file_store(tmp_path))
    fake.revoke_all()  # the user removed Enzo at myaccount.google.com/connections
    assert await sign_in.sign_out() == Revocation("already_ended")  # Google: invalid_token
    assert sign_in.credential() is None


async def test_a_new_client_ends_the_old_sign_in(tmp_path: Path) -> None:
    fake = FakeGoogle()
    store = file_store(tmp_path)
    sign_in = await signed_in(fake, store)
    other = json.dumps({"installed": {"client_id": "99-other.apps.googleusercontent.com"}})
    await sign_in.set_client(other)
    assert "google" not in store.connections()
    assert fake._grants[0].revoked  # the old client's grant was revoked, not left behind
    assert sign_in.client() is not None


# ---------- the client Enzo ships (ADR 0112) ----------


async def test_the_shipped_client_signs_in_with_no_setup(tmp_path: Path) -> None:
    sign_in = GoogleSignIn(file_store(tmp_path), FakeGoogle().client(), shipped=CLIENT)
    assert sign_in.client() == (CLIENT, "enzo")
    assert sign_in.uses_shipped()
    q = query(sign_in.authorize_url(sign_in.start(CALLBACK)))
    assert q["client_id"] == CLIENT.client_id


async def test_the_users_own_client_wins_and_forgetting_it_goes_back(tmp_path: Path) -> None:
    fake = FakeGoogle()
    store = file_store(tmp_path)
    shipped = GoogleClient(client_id="1-enzo.apps.googleusercontent.com")
    sign_in = await signed_in(fake, store)  # with the user's own client
    sign_in._shipped = shipped
    assert sign_in.client() == (CLIENT, "yours")
    assert not sign_in.uses_shipped()
    await sign_in.forget_client()
    assert sign_in.client() == (shipped, "enzo")
    assert "google" not in store.connections()  # its tokens only work with the client that is gone
    assert fake._grants[0].revoked
    await sign_in.forget_client()  # nothing left to forget: nothing happens


async def test_forgetting_your_client_keeps_a_sign_in_made_with_enzos(tmp_path: Path) -> None:
    store = file_store(tmp_path)
    sign_in = await signed_in(FakeGoogle(), store)
    store.forget_record("google-client")
    sign_in._shipped = CLIENT  # the tokens in the store belong to it
    await sign_in.forget_client()
    assert "google" in store.connections()


async def test_a_replaced_shipped_secret_asks_for_an_update_and_keeps_the_sign_in(
    tmp_path: Path,
) -> None:
    store = file_store(tmp_path)
    fake = FakeGoogle()
    sign_in = await signed_in(fake, store)
    store.forget_record("google-client")
    old = GoogleClient(client_id=CLIENT.client_id, client_secret=SecretStr("turned-off"))
    sign_in._shipped = old
    with pytest.raises(AuthError, match="Run enzo update") as raised:
        await sign_in.access_token(renew=True)
    assert "turned-off" not in str(raised.value)
    assert "google" in store.connections()
    sign_in._shipped = CLIENT  # what the update brings: the same client, its new secret
    assert await sign_in.access_token(renew=True)


def test_the_client_comes_from_the_release_metadata(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    good = {"client_id": CLIENT.client_id, "client_secret": SECRET}
    cases: list[tuple[dict[str, Any] | None, bool]] = [
        (None, False),  # a clone
        ({"version": "1"}, False),  # a build without the values
        ({"google_client": good}, True),
        ({"google_client": {"client_id": "nonsense", "client_secret": SECRET}}, False),
    ]
    for meta, present in cases:
        monkeypatch.setattr("enzo.tui.release_meta", lambda meta=meta: meta)
        found = shipped_google()
        assert (found is not None) is present
        assert SECRET not in repr(found)
    assert SECRET not in caplog.text
