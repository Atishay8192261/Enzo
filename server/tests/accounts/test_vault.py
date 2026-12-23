"""The vault keeps secrets encrypted or in the OS keychain, and refuses anything weaker."""

import base64
import json
import multiprocessing
import os
import stat
from pathlib import Path
from typing import Any

import keyring
import keyring.backends.fail
import keyring.backends.null
import pytest

from enzo.accounts import vault as v
from enzo.accounts.vault import (
    EncryptedFileVault,
    KeyringVault,
    VaultCorruptError,
    VaultUnavailableError,
    generate_key,
    open_vault,
    write_private,
)
from tests.fakes import fake_key

SECRET = fake_key("vault")


def key() -> bytes:
    return base64.urlsafe_b64decode(generate_key())


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_round_trips_and_never_writes_plaintext(tmp_path: Path) -> None:
    path = tmp_path / "cfg" / "vault.json"
    vault = EncryptedFileVault(path, key())
    vault.set("provider:anthropic", SECRET)
    assert vault.get("provider:anthropic") == SECRET
    assert SECRET.encode() not in path.read_bytes()
    assert (mode(path), mode(path.parent)) == (0o600, 0o700)


def test_missing_entries_are_none_and_delete_is_idempotent(tmp_path: Path) -> None:
    vault = EncryptedFileVault(tmp_path / "vault.json", key())
    assert vault.get("provider:x") is None
    vault.delete("provider:x")
    vault.set("provider:x", SECRET)
    vault.delete("provider:x")
    assert vault.get("provider:x") is None


def test_a_wrong_key_fails_loudly(tmp_path: Path) -> None:
    path = tmp_path / "vault.json"
    EncryptedFileVault(path, key()).set("provider:x", SECRET)
    with pytest.raises(VaultCorruptError, match="wrong ENZO_VAULT_KEY"):
        EncryptedFileVault(path, key()).get("provider:x")


def test_unreadable_lists_only_the_entries_this_key_cannot_open(tmp_path: Path) -> None:
    path = tmp_path / "vault.json"
    EncryptedFileVault(path, key()).set("provider:old", SECRET)
    vault = EncryptedFileVault(path, key())
    assert vault.unreadable() == ["provider:old"]
    vault.set("provider:new", SECRET)
    assert vault.unreadable() == ["provider:old"]


def test_doctor_says_when_the_vault_key_cannot_open_saved_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from enzo import cli  # noqa: PLC0415

    saved_with = generate_key()
    EncryptedFileVault(tmp_path / "vault.json", v.parse_key(saved_with)).set("provider:x", SECRET)
    monkeypatch.setenv("ENZO_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("ENZO_VAULT_KEY", saved_with)
    assert cli._check_vault() == ("✓", "Credential vault: encrypted file")
    monkeypatch.setenv("ENZO_VAULT_KEY", generate_key())
    assert cli._check_vault() == (
        "✗",
        "Credential vault: this key can't open 1 saved credential (provider:x). Use the "
        "ENZO_VAULT_KEY they were saved with, or connect those accounts again.",
    )
    monkeypatch.delenv("ENZO_VAULT_KEY")
    v.write_private(tmp_path / "vault.key", generate_key() + "\n")
    mark, line = cli._check_vault()
    assert mark == "✗"
    assert "Use the vault.key they were saved with" in line


def test_a_modified_file_fails_loudly(tmp_path: Path) -> None:
    path = tmp_path / "vault.json"
    vault = EncryptedFileVault(path, key())
    vault.set("provider:x", SECRET)
    raw = json.loads(path.read_text())
    data = bytearray(base64.urlsafe_b64decode(raw["entries"]["provider:x"]["data"]))
    data[0] ^= 1
    raw["entries"]["provider:x"]["data"] = base64.urlsafe_b64encode(bytes(data)).decode()
    path.write_text(json.dumps(raw))
    with pytest.raises(VaultCorruptError):
        vault.get("provider:x")


def test_entries_cannot_be_swapped_between_names(tmp_path: Path) -> None:
    """The name is bound into the ciphertext: copying xai's entry under openai's name fails."""
    path = tmp_path / "vault.json"
    vault = EncryptedFileVault(path, key())
    vault.set("provider:xai", SECRET)
    raw = json.loads(path.read_text())
    raw["entries"]["provider:openai"] = raw["entries"]["provider:xai"]
    path.write_text(json.dumps(raw))
    with pytest.raises(VaultCorruptError):
        vault.get("provider:openai")


def test_each_write_uses_a_fresh_nonce(tmp_path: Path) -> None:
    path = tmp_path / "vault.json"
    vault = EncryptedFileVault(path, key())
    vault.set("provider:x", SECRET)
    first = json.loads(path.read_text())["entries"]["provider:x"]
    vault.set("provider:x", SECRET)
    second = json.loads(path.read_text())["entries"]["provider:x"]
    assert first["nonce"] != second["nonce"]


def test_the_key_must_be_32_bytes(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="32 bytes"):
        EncryptedFileVault(tmp_path / "vault.json", b"short")


def test_a_failed_write_leaves_the_old_file_and_no_temp_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "index.json"
    write_private(path, "old")

    def broken(*_: Any) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", broken)
    with pytest.raises(OSError, match="disk full"):
        write_private(path, "new")
    assert path.read_text() == "old"
    assert [p.name for p in tmp_path.iterdir()] == ["index.json"]


def test_open_vault_uses_the_encrypted_file_when_a_key_is_set(tmp_path: Path) -> None:
    vault = open_vault(tmp_path, generate_key())
    assert isinstance(vault, EncryptedFileVault)
    vault.set("provider:x", SECRET)
    assert (tmp_path / "vault.json").exists()


class MemoryKeychain:
    """Stands in for a real OS keychain backend."""

    priority = 5

    def __init__(self) -> None:
        self.saved: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, name: str) -> str | None:
        return self.saved.get((service, name))

    def set_password(self, service: str, name: str, value: str) -> None:
        self.saved[(service, name)] = value

    def delete_password(self, service: str, name: str) -> None:
        if (service, name) not in self.saved:
            raise keyring.errors.PasswordDeleteError(name)
        del self.saved[(service, name)]


def test_open_vault_uses_a_real_keychain(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    chain = MemoryKeychain()
    monkeypatch.setattr(keyring, "get_keyring", lambda: chain)
    vault = open_vault(tmp_path, None)
    assert isinstance(vault, KeyringVault)
    vault.set("provider:x", SECRET)
    assert chain.saved == {("enzo", "provider:x"): SECRET}
    assert vault.get("provider:x") == SECRET
    vault.delete("provider:x")
    vault.delete("provider:x")  # already gone: no error
    assert list(tmp_path.iterdir()) == []  # nothing written to disk


def plaintext_backend() -> object:
    cls = type("PlaintextKeyring", (MemoryKeychain,), {"__module__": "keyrings.alt.file"})
    return cls()


def weak_backend() -> object:
    cls = type("Weak", (MemoryKeychain,), {"priority": 0.5})
    return cls()


@pytest.mark.parametrize(
    "backend",
    [keyring.backends.fail.Keyring, keyring.backends.null.Keyring, plaintext_backend, weak_backend],
    ids=["fail", "null", "keyrings.alt plaintext", "low priority"],
)
def test_open_vault_refuses_insecure_backends(
    backend: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(keyring, "get_keyring", backend)
    with pytest.raises(VaultUnavailableError, match="enzo-server --new-vault-key"):
        open_vault(tmp_path, None)
    assert list(tmp_path.iterdir()) == []


def test_generated_keys_are_32_random_bytes() -> None:
    a, b = generate_key(), generate_key()
    assert a != b
    assert len(base64.urlsafe_b64decode(a)) == v.KEY_BYTES


WRITES = 100


def _write_many(path: str, key_text: str, who: int, go: Any) -> None:
    vault = EncryptedFileVault(Path(path), base64.urlsafe_b64decode(key_text))
    go.wait(30)  # all start together
    for i in range(WRITES):
        vault.set(f"record:{who}-{i}", f"value {who}-{i}")


def test_writes_from_several_processes_at_once_are_all_kept(tmp_path: Path) -> None:
    """Security review M12: 169 of 400 writes were lost when processes wrote together (the
    gateway renewing a token while ``enzo login`` saves a key)."""
    path, key_text = tmp_path / "vault.json", generate_key()
    ctx = multiprocessing.get_context("spawn")
    go = ctx.Event()
    workers = [ctx.Process(target=_write_many, args=(str(path), key_text, w, go)) for w in range(4)]
    for w in workers:
        w.start()
    go.set()
    for w in workers:
        w.join(60)
        assert w.exitcode == 0
    vault = EncryptedFileVault(path, base64.urlsafe_b64decode(key_text))
    for who in range(4):
        for i in range(WRITES):
            assert vault.get(f"record:{who}-{i}") == f"value {who}-{i}"


@pytest.mark.parametrize("bad", ["not base64 at all!", generate_key()[:20], "  "])
def test_a_key_that_is_not_one_says_so(tmp_path: Path, bad: str) -> None:
    with pytest.raises(VaultUnavailableError, match="not a valid key"):
        open_vault(tmp_path, bad.strip() or "x")


def no_keychain(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(keyring, "get_keyring", keyring.backends.fail.Keyring)


def test_no_keychain_makes_a_private_key_file_once_and_warns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Linux or WSL with no keychain: connecting a key works, with a key file only the user can
    read, and a warning that it is less safe than a keychain."""
    no_keychain(monkeypatch)
    config = tmp_path / "config"
    vault = open_vault(config, None, make_key=True)
    assert isinstance(vault, EncryptedFileVault)
    made = config / v.KEY_FILE
    assert mode(made) == 0o600
    assert mode(config) == 0o700
    assert "less safe than a keychain" in caplog.text
    assert made.read_text().strip() not in caplog.text
    vault.set("anthropic", SECRET)

    # The next start uses the same file, quietly.
    caplog.clear()
    again = open_vault(config, None, make_key=True)
    assert again.get("anthropic") == SECRET
    assert caplog.text == ""
    assert SECRET not in (config / "vault.json").read_text()


def test_doctor_before_the_first_start_says_the_key_file_comes_then(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A fresh install with no keychain: doctor notes the key file is made on the first start,
    makes none itself, and still fails when a new key would hide credentials saved before."""
    from enzo import cli  # noqa: PLC0415

    no_keychain(monkeypatch)
    monkeypatch.delenv("ENZO_VAULT_KEY", raising=False)
    monkeypatch.setenv("ENZO_CONFIG_DIR", str(tmp_path))
    assert cli._check_vault() == (
        "·",
        "Credential vault: not made yet. There is no keychain here, so Enzo makes a private key "
        "file (vault.key) on its first start.",
    )
    assert not (tmp_path / v.KEY_FILE).exists()
    (tmp_path / "vault.json").write_text('{"version": 1, "entries": {}}')
    mark, line = cli._check_vault()
    assert mark == "✗"
    assert "Set ENZO_VAULT_KEY" in line


def test_no_key_file_is_made_without_asking_for_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``enzo doctor`` and other readers never make one: only the gateway's start does."""
    no_keychain(monkeypatch)
    with pytest.raises(VaultUnavailableError, match="no OS keychain"):
        open_vault(tmp_path, None)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    ("name", "text"),
    [("vault.json", "{}"), ("connections.json", '{"anthropic": {"method": "api_key"}}')],
    ids=["a vault whose key is missing", "connections kept in a keychain"],
)
def test_no_key_file_is_made_over_credentials_saved_elsewhere(
    name: str, text: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A new key would hide what was saved before (a lost key, a keychain that is not running)."""
    no_keychain(monkeypatch)
    (tmp_path / name).write_text(text)
    with pytest.raises(VaultUnavailableError, match="did not make a key file"):
        open_vault(tmp_path, None, make_key=True)
    assert not (tmp_path / v.KEY_FILE).exists()


def test_an_empty_connection_list_still_gets_a_key_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    no_keychain(monkeypatch)
    (tmp_path / "connections.json").write_text("{}")
    assert isinstance(open_vault(tmp_path, None, make_key=True), EncryptedFileVault)


def test_two_starts_at_once_share_one_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    no_keychain(monkeypatch)
    first = generate_key()
    real = v.create_key_file

    def raced(config: Path) -> Path:
        write_private(config / v.KEY_FILE, first + "\n")  # another start won the race
        return real(config)

    monkeypatch.setattr(v, "create_key_file", raced)
    vault = open_vault(tmp_path, None, make_key=True)
    vault.set("anthropic", SECRET)
    assert open_vault(tmp_path, first).get("anthropic") == SECRET


def test_a_real_keychain_is_used_before_making_a_key_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chain = MemoryKeychain()
    monkeypatch.setattr(keyring, "get_keyring", lambda: chain)
    assert isinstance(open_vault(tmp_path, None, make_key=True), KeyringVault)
    assert not (tmp_path / v.KEY_FILE).exists()
