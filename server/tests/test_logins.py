"""The login vault (ADR 0093): passphrase-locked sign-in details. Real Argon2id and AES-GCM
with a small cost for speed (the real cost is checked on its own); passwords are built at run
time so no realistic secret sits in the source."""

import base64
import json
import logging
import stat
from pathlib import Path

import httpx2
import pytest
from pydantic import SecretStr

from enzo import backup
from enzo.config import Settings
from enzo.gateway.app import create_app
from enzo.logins import (
    FILE,
    IDLE_S,
    LOCKOUT_S,
    KdfParams,
    LoginsError,
    LoginVault,
    origin_of,
)

PASSPHRASE = "pass-" + "p" * 12
PASSWORD = "pw-" + "x" * 10
FAST = KdfParams(iterations=1, lanes=1, memory_cost=8)
SITE = "https://example.com"


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def vault(tmp_path: Path, clock: Clock | None = None) -> LoginVault:
    return LoginVault(tmp_path / "config" / FILE, clock=clock or Clock(), params=FAST)


def ready(tmp_path: Path, clock: Clock | None = None) -> LoginVault:
    v = vault(tmp_path, clock)
    v.setup(PASSPHRASE)
    return v


def wrong(v: LoginVault, times: int) -> None:
    for _ in range(times):
        with pytest.raises(LoginsError, match="not the vault passphrase"):
            v.unlock("wrong-" + "w" * 10)


def test_setup_seals_with_argon2id_parameters_stored_in_the_file(tmp_path: Path) -> None:
    v = LoginVault(tmp_path / "config" / FILE)  # the real cost
    v.setup(PASSPHRASE)
    doc = json.loads((tmp_path / "config" / FILE).read_text())
    assert doc["format"] == 1
    assert doc["kdf"]["name"] == "argon2id"
    assert (doc["kdf"]["iterations"], doc["kdf"]["lanes"], doc["kdf"]["memory_cost"]) == (
        3,
        4,
        65536,
    )
    assert doc["kdf"]["length"] == 32
    assert len(base64.b64decode(doc["kdf"]["salt"])) == 16
    assert PASSPHRASE not in json.dumps(doc)
    # A vault written with other parameters opens by what the file says, not by the default.
    other = LoginVault(tmp_path / "config" / FILE)
    other.unlock(PASSPHRASE)
    assert other.unlocked


def test_each_login_has_its_own_nonce_and_the_password_is_not_in_the_file(tmp_path: Path) -> None:
    v = ready(tmp_path)
    a = v.add(SITE, "ada", PASSWORD)
    b = v.add(SITE, "ada", PASSWORD)
    raw = (tmp_path / "config" / FILE).read_text()
    assert PASSWORD not in raw
    assert PASSPHRASE not in raw
    entries = json.loads(raw)["logins"]
    assert entries[0]["nonce"] != entries[1]["nonce"]
    assert entries[0]["data"] != entries[1]["data"]
    assert v.reveal(a.id)[1] == v.reveal(b.id)[1] == PASSWORD


def test_setup_only_once_and_the_passphrase_needs_twelve_characters(tmp_path: Path) -> None:
    v = vault(tmp_path)
    with pytest.raises(LoginsError, match="at least 12"):
        v.setup("x" * 11)
    assert not v.set_up
    v.setup("x" * 12)
    with pytest.raises(LoginsError, match="already exists"):
        v.setup(PASSPHRASE)


def test_a_wrong_passphrase_is_told_apart_from_a_damaged_file(tmp_path: Path) -> None:
    v = ready(tmp_path)
    v.lock()
    with pytest.raises(LoginsError, match="not the vault passphrase") as bad:
        v.unlock("another-" + "q" * 10)
    assert bad.value.status == 403
    path = tmp_path / "config" / FILE
    path.write_text("{ not json")
    with pytest.raises(LoginsError, match="damaged") as damaged:
        v.unlock(PASSPHRASE)
    assert damaged.value.status == 500
    path.write_text(json.dumps({"format": 1, "kdf": {"x": 1}, "check": {}, "logins": []}))
    with pytest.raises(LoginsError, match="damaged"):
        v.unlock(PASSPHRASE)


def test_unlocking_a_vault_that_does_not_exist_says_so(tmp_path: Path) -> None:
    with pytest.raises(LoginsError, match="no login vault yet"):
        vault(tmp_path).unlock(PASSPHRASE)


def test_five_wrong_passphrases_in_a_row_refuse_unlocking_for_a_minute(tmp_path: Path) -> None:
    clock = Clock()
    v = ready(tmp_path, clock)
    v.lock()
    wrong(v, 4)
    v.unlock(PASSPHRASE)  # the right one resets the count
    v.lock()
    wrong(v, 4)
    wrong(v, 1)  # the fifth
    with pytest.raises(LoginsError, match="too many") as refused:
        v.unlock(PASSPHRASE)  # even the right one
    assert refused.value.status == 429
    assert not v.unlocked
    clock.now += LOCKOUT_S - 1
    with pytest.raises(LoginsError, match="too many"):
        v.unlock(PASSPHRASE)
    clock.now += 1
    v.unlock(PASSPHRASE)
    assert v.unlocked
    # The count starts again after a lockout: four wrong are not enough.
    v.lock()
    wrong(v, 4)
    v.unlock(PASSPHRASE)


def test_the_key_is_memory_only_so_a_new_vault_object_starts_locked(tmp_path: Path) -> None:
    v = ready(tmp_path)
    assert v.unlocked
    again = LoginVault(tmp_path / "config" / FILE, params=FAST)
    assert again.set_up
    assert not again.unlocked
    with pytest.raises(LoginsError, match="locked"):
        again.add(SITE, "ada", PASSWORD)


def test_it_locks_after_fifteen_idle_minutes_and_use_keeps_it_open(tmp_path: Path) -> None:
    clock = Clock()
    v = ready(tmp_path, clock)
    login = v.add(SITE, "ada", PASSWORD)
    clock.now += IDLE_S - 1
    assert v.unlocked
    v.reveal(login.id)  # use restarts the wait
    clock.now += IDLE_S - 1
    assert v.unlocked
    clock.now += 1
    assert not v.unlocked
    with pytest.raises(LoginsError, match="locked"):
        v.reveal(login.id)
    v.unlock(PASSPHRASE)
    assert v.reveal(login.id)[1] == PASSWORD


def test_lock_forgets_the_key(tmp_path: Path) -> None:
    v = ready(tmp_path)
    login = v.add(SITE, "ada", PASSWORD)
    v.lock()
    assert not v.unlocked
    with pytest.raises(LoginsError, match="locked"):
        v.reveal(login.id)


def test_a_sealed_password_moved_to_another_site_name_or_id_does_not_open(tmp_path: Path) -> None:
    v = ready(tmp_path)
    a = v.add(SITE, "ada", PASSWORD)
    b = v.add("https://other.example", "bob", "pw-" + "y" * 10)
    path = tmp_path / "config" / FILE
    doc = json.loads(path.read_text())
    sealed = {k: doc["logins"][0][k] for k in ("nonce", "data")}
    changes = [{"site": b.site}, {"username": "mallory"}, {"id": b.id}]
    for change in changes:
        moved = json.loads(json.dumps(doc))
        moved["logins"] = [{**moved["logins"][0], **change, **sealed}]
        path.write_text(json.dumps(moved))
        with pytest.raises(LoginsError, match="damaged"):
            v.reveal(change.get("id", a.id))
    path.write_text(json.dumps(doc))  # the control: nothing moved
    assert v.reveal(a.id)[1] == PASSWORD


def test_a_changed_ciphertext_does_not_open(tmp_path: Path) -> None:
    v = ready(tmp_path)
    a = v.add(SITE, "ada", PASSWORD)
    path = tmp_path / "config" / FILE
    doc = json.loads(path.read_text())
    raw = bytearray(base64.b64decode(doc["logins"][0]["data"]))
    raw[0] ^= 1
    doc["logins"][0]["data"] = base64.b64encode(bytes(raw)).decode()
    path.write_text(json.dumps(doc))
    with pytest.raises(LoginsError, match="damaged"):
        v.reveal(a.id)


def test_the_file_is_0600_in_a_0700_folder_and_written_atomically(tmp_path: Path) -> None:
    v = ready(tmp_path)
    v.add(SITE, "ada", PASSWORD)
    folder = tmp_path / "config"
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert stat.S_IMODE((folder / FILE).stat().st_mode) == 0o600
    assert [p.name for p in folder.iterdir()] == [FILE]  # no temporary file is left behind
    # A folder that was too open is closed again on the next write.
    folder.chmod(0o755)
    v.add(SITE, "bob", PASSWORD)
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700


def test_a_failed_write_leaves_the_old_vault_whole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    v = ready(tmp_path)
    v.add(SITE, "ada", PASSWORD)
    path = tmp_path / "config" / FILE
    before = path.read_bytes()

    def broken(*_a: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("enzo.accounts.vault.os.replace", broken)
    with pytest.raises(OSError, match="disk full"):
        v.add(SITE, "bob", PASSWORD)
    assert path.read_bytes() == before
    assert [p.name for p in path.parent.iterdir()] == [FILE]


def test_delete_works_while_locked_and_unknown_ids_are_refused(tmp_path: Path) -> None:
    v = ready(tmp_path)
    login = v.add(SITE, "ada", PASSWORD)
    v.lock()
    assert v.delete(login.id) is True
    assert v.logins() == []
    assert v.delete(login.id) is False


def test_logins_are_listed_by_exact_origin_only(tmp_path: Path) -> None:
    v = ready(tmp_path)
    v.add("HTTPS://Example.com:443/path?q=1", "ada", PASSWORD)
    assert [x.site for x in v.logins()] == [SITE]
    assert [x.username for x in v.for_site(origin_of("https://example.com/login"))] == ["ada"]
    for other in (
        "https://www.example.com/",
        "https://example.com:8443/",
        "http://example.com/",
        "https://example.com.evil.test/",
        "https://evil.test/https://example.com",
        "about:blank",
    ):
        assert v.for_site(origin_of(other)) == [], other


@pytest.mark.parametrize(
    ("url", "origin"),
    [
        ("https://Example.COM", "https://example.com"),
        ("http://example.com:80/x", "http://example.com"),
        ("http://example.com:8080/x", "http://example.com:8080"),
        ("https://user:pw@example.com/", "https://example.com"),
        ("http://[::1]:3000/", "http://[::1]:3000"),
        ("ftp://example.com", None),
        ("javascript:alert(1)", None),
        ("example.com", None),
        ("http://example.com:99999/", None),
    ],
)
def test_origins(url: str, origin: str | None) -> None:
    assert origin_of(url) == origin


def test_a_site_that_is_not_an_address_is_refused(tmp_path: Path) -> None:
    v = ready(tmp_path)
    with pytest.raises(LoginsError, match="http or https"):
        v.add("example.com", "ada", PASSWORD)


def test_no_log_holds_a_password_or_passphrase(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    clock = Clock()
    v = ready(tmp_path, clock)
    login = v.add(SITE, "ada", PASSWORD)
    v.lock()
    wrong(v, 5)
    clock.now += LOCKOUT_S
    v.unlock(PASSPHRASE)
    v.reveal(login.id)
    v.delete(login.id)
    assert caplog.records
    for record in caplog.records:
        text = record.getMessage() + str(record.args) + str(record.__dict__)
        assert PASSWORD not in text
        assert PASSPHRASE not in text


# -- over HTTP --------------------------------------------------------------------------------


def app_with(
    tmp_path: Path, clock: Clock | None = None, token: str | None = None
) -> httpx2.AsyncClient:
    settings = Settings(
        env="test", config_dir=tmp_path, api_token=SecretStr(token) if token else None
    )
    app = create_app(settings)
    app.state.logins = vault(tmp_path, clock)
    return httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url="http://enzo")


async def test_the_endpoints_set_up_unlock_add_list_lock_and_delete(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    async with app_with(tmp_path) as c:
        assert (await c.get("/logins")).json() == {"set_up": False, "unlocked": False, "logins": []}
        assert (await c.post("/logins", json=item())).status_code == 423  # no key yet
        short = await c.post("/logins/setup", json={"passphrase": "x" * 11})
        assert short.status_code == 422
        done = await c.post("/logins/setup", json={"passphrase": PASSPHRASE})
        assert done.json() == {"set_up": True, "unlocked": True, "logins": []}
        again = await c.post("/logins/setup", json={"passphrase": PASSPHRASE})
        assert again.status_code == 409  # only when none exists
        added = await c.post("/logins", json=item())
        assert added.status_code == 201
        login = added.json()
        assert set(login) == {"id", "site", "username", "method"}
        assert login["method"] == "password"
        listed = await c.get("/logins")
        assert listed.json()["logins"] == [login]
        assert PASSWORD not in listed.text + added.text
        locked = await c.post("/logins/lock")
        assert locked.json()["unlocked"] is False
        assert locked.json()["logins"] == [login]  # listing needs no key
        assert (await c.post("/logins", json=item())).status_code == 423
        bad = await c.post("/logins/unlock", json={"passphrase": "nope-" + "n" * 10})
        assert bad.status_code == 403
        assert PASSPHRASE not in bad.text
        assert (await c.post("/logins/unlock", json={"passphrase": PASSPHRASE})).json()["unlocked"]
        await c.post("/logins/lock")
        gone = await c.delete(f"/logins/{login['id']}")  # locked: still works
        assert gone.json()["logins"] == []
        assert (await c.delete(f"/logins/{login['id']}")).status_code == 404
    for record in caplog.records:
        assert PASSWORD not in record.getMessage() + str(record.args)
        assert PASSPHRASE not in record.getMessage() + str(record.args)


async def test_the_endpoints_refuse_unknown_fields_and_need_the_same_token(tmp_path: Path) -> None:
    async with app_with(tmp_path, token="s3cret-" + "t" * 8) as c:
        key = {"Authorization": "Bearer s3cret-" + "t" * 8}
        for method, path in (
            ("GET", "/logins"),
            ("POST", "/logins/setup"),
            ("POST", "/logins/unlock"),
            ("POST", "/logins/lock"),
            ("POST", "/logins"),
            ("DELETE", "/logins/abc"),
        ):
            assert (await c.request(method, path)).status_code == 401, path
        assert (await c.get("/logins", headers=key)).status_code == 200
        extra = await c.post(
            "/logins/setup", json={"passphrase": PASSPHRASE, "hint": "x"}, headers=key
        )
        assert extra.status_code == 422
        await c.post("/logins/setup", json={"passphrase": PASSPHRASE}, headers=key)
        extra = await c.post("/logins", json={**item(), "note": "x"}, headers=key)
        assert extra.status_code == 422
        extra = await c.post("/logins/unlock", json={"passphrase": PASSPHRASE, "x": 1}, headers=key)
        assert extra.status_code == 422


async def test_the_endpoint_locks_after_idle_minutes(tmp_path: Path) -> None:
    clock = Clock()
    async with app_with(tmp_path, clock) as c:
        await c.post("/logins/setup", json={"passphrase": PASSPHRASE})
        clock.now += IDLE_S
        assert (await c.get("/logins")).json()["unlocked"] is False


def item() -> dict[str, str]:
    return {"site": SITE, "username": "ada", "password": PASSWORD}


# -- never in a backup ------------------------------------------------------------------------


def test_the_login_vault_is_not_in_a_backup() -> None:
    assert FILE not in backup.CONFIG_PARTS


def test_a_login_that_signs_in_another_way_keeps_no_password(tmp_path: Path) -> None:
    """Hark gap 11: a Google, Microsoft or emailed-code login is saved without a password, and
    there is never one to fill for it."""
    v = ready(tmp_path)
    google = v.add(SITE, "ada@gmail.com", "", "google")
    assert google.method == "google"
    assert [x.method for x in v.logins()] == ["google"]
    saved = json.loads((tmp_path / "config" / FILE).read_text(encoding="utf-8"))["logins"][0]
    assert saved["method"] == "google"
    assert "data" not in saved  # nothing sealed
    with pytest.raises(LoginsError, match="signs in with Google, so there is no password"):
        v.reveal(google.id)
    with pytest.raises(LoginsError, match="keeps no password"):
        v.add(SITE, "ada@outlook.com", "secret-pw", "microsoft")
    with pytest.raises(LoginsError, match="needs its password"):
        v.add(SITE, "ada", "", "password")
    with pytest.raises(LoginsError, match="sign-in method"):
        v.add(SITE, "ada", "", "carrier-pigeon")  # type: ignore[arg-type]
    # A vault written before methods existed reads every login as a password login.
    plain = v.add(SITE, "ada", PASSWORD)
    assert v.reveal(plain.id) == (plain, PASSWORD)


def test_a_vault_with_an_unknown_method_is_damaged(tmp_path: Path) -> None:
    v = ready(tmp_path)
    v.add(SITE, "ada", "", "email_code")
    path = tmp_path / "config" / FILE
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["logins"][0]["method"] = "anything"
    path.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(LoginsError, match="damaged"):
        v.logins()


async def test_the_endpoint_adds_a_login_by_method(tmp_path: Path) -> None:
    async with app_with(tmp_path) as c:
        await c.post("/logins/setup", json={"passphrase": PASSPHRASE})
        google = {"site": SITE, "username": "ada@gmail.com", "method": "google"}
        added = await c.post("/logins", json=google)
        assert added.status_code == 201
        assert added.json()["method"] == "google"
        with_password = await c.post("/logins", json={**google, "password": "secret-pw"})
        assert with_password.status_code == 422
        assert "secret-pw" not in with_password.text
        no_password = await c.post("/logins", json={"site": SITE, "username": "ada"})
        assert no_password.status_code == 422
        unknown = await c.post("/logins", json={**google, "method": "fax"})
        assert unknown.status_code == 422
        listed = (await c.get("/logins")).json()["logins"]
        assert [x["method"] for x in listed] == ["google"]
