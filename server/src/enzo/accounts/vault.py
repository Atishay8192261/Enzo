"""Secret storage. OS keychain when one exists, else an encrypted file; never plaintext (§11.2)."""

import base64
import binascii
import contextlib
import fcntl
import json
import logging
import os
import secrets
import tempfile
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Protocol

import keyring
import keyring.backend
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from enzo.paths import private_dir

SERVICE = "enzo"
KEY_BYTES = 32
#: The vault key of an always-on Enzo (``enzo deploy``, ADR 0034): a machine that starts Enzo at
#: boot has no unlocked keychain, so the key lives in this owner-only file beside the vault.
KEY_FILE = "vault.key"
#: Said once when Enzo makes ``vault.key`` itself on a machine with no keychain (Linux, WSL).
MADE_KEY_WARNING = (
    "This computer has no system keychain, so Enzo made a key file, {path}, that only you can "
    "read. Your saved keys are encrypted with it. This is less safe than a keychain: anyone who "
    "can read your files can read your keys. Keep this file private and out of backups you share."
)

log = logging.getLogger("enzo.accounts.vault")


_known: set[str] = set()
_known_lock = threading.Lock()


#: In a JSON entry (a credential), the fields that hold secrets: ``api_key``, ``client_secret``,
#: ``access_token``... Its other texts (an email, a scope, a date) stay readable in the log.
_SECRET_FIELDS = ("key", "secret", "token")


def _learn(value: str) -> None:
    """Remember a stored secret for the log's redaction: the exact value, so a key with no known
    shape is removed too. For a JSON entry, its secret fields' values instead, at any depth (an
    MCP server's sign-in keeps its tokens under ``tokens``, ADR 0098)."""
    found = [value]
    try:
        parsed = json.loads(value)
    except ValueError:
        parsed = None
    if isinstance(parsed, dict):
        found = []
        stack = [parsed]
        while stack:
            for k, v in stack.pop().items():
                if isinstance(v, dict):
                    stack.append(v)
                elif isinstance(v, str) and k.endswith(_SECRET_FIELDS):
                    found.append(v)
    with _known_lock:
        _known.update(found)


def known_secrets() -> tuple[str, ...]:
    """Every secret this process has stored in, or read from, a vault (old values stay)."""
    with _known_lock:
        return tuple(_known)


def forget_known() -> None:
    with _known_lock:
        _known.clear()


class VaultUnavailableError(RuntimeError):
    """No secure place to keep secrets. Enzo refuses to fall back to plaintext."""


class VaultCorruptError(RuntimeError):
    """The vault could not be decrypted: wrong key, or the file was changed."""


class Vault(Protocol):
    def get(self, name: str) -> str | None: ...
    def set(self, name: str, value: str) -> None: ...
    def delete(self, name: str) -> None: ...


class KeyringVault:
    """The OS keychain (macOS Keychain, Windows Credential Locker, Secret Service on Linux)."""

    def __init__(self, backend: keyring.backend.KeyringBackend) -> None:
        self._backend = backend

    def get(self, name: str) -> str | None:
        value = self._backend.get_password(SERVICE, name)
        if value is not None:
            _learn(value)
        return value

    def set(self, name: str, value: str) -> None:
        _learn(value)
        self._backend.set_password(SERVICE, name, value)

    def delete(self, name: str) -> None:
        with contextlib.suppress(keyring.errors.PasswordDeleteError):
            self._backend.delete_password(SERVICE, name)


class EncryptedFileVault:
    """AES-256-GCM per entry; the entry name is the associated data, so entries can't be swapped."""

    def __init__(self, path: Path, key: bytes) -> None:
        if len(key) != KEY_BYTES:
            msg = f"vault key must be {KEY_BYTES} bytes"
            raise ValueError(msg)
        self._path = path
        self._aead = AESGCM(key)
        for name in self._read():
            with contextlib.suppress(VaultCorruptError):
                self.get(name)  # learns each value, so the log hides what is already stored

    def get(self, name: str) -> str | None:
        entry = self._read().get(name)
        if entry is None:
            return None
        try:
            plain = self._aead.decrypt(_b64d(entry["nonce"]), _b64d(entry["data"]), name.encode())
        except InvalidTag as exc:
            msg = f"cannot decrypt vault entry {name!r}: wrong ENZO_VAULT_KEY or a modified file"
            raise VaultCorruptError(msg) from exc
        value = plain.decode()
        _learn(value)
        return value

    def unreadable(self) -> list[str]:
        """The saved entries this key cannot open: a different key, or a modified file."""
        bad = []
        for name in self._read():
            try:
                self.get(name)
            except VaultCorruptError:
                bad.append(name)
        return bad

    def set(self, name: str, value: str) -> None:
        _learn(value)
        nonce = secrets.token_bytes(12)
        data = self._aead.encrypt(nonce, value.encode(), name.encode())
        with locked(self._path):
            entries = self._read()
            entries[name] = {"nonce": _b64e(nonce), "data": _b64e(data)}
            self._write(entries)

    def delete(self, name: str) -> None:
        with locked(self._path):
            entries = self._read()
            if entries.pop(name, None) is not None:
                self._write(entries)

    def _read(self) -> dict[str, dict[str, str]]:
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        entries: dict[str, dict[str, str]] = raw["entries"]
        return entries

    def _write(self, entries: dict[str, dict[str, str]]) -> None:
        write_private(self._path, json.dumps({"version": 1, "entries": entries}, indent=2))


_in_process = threading.Lock()


@contextlib.contextmanager
def locked(path: Path) -> Iterator[None]:
    """Only one writer at a time, across this process's threads and Enzo's other processes
    (the gateway, ``enzo login``, a sign-in callback): a read, change and write of the whole
    file is otherwise lost when two overlap (security review M12, a lost refresh token)."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with _in_process:
        fd = os.open(path.with_name(f".{path.name}.lock"), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            _lock_file(fd)
            yield
        finally:
            os.close(fd)  # closing it lets the lock go


def _lock_file(fd: int) -> None:
    fcntl.flock(fd, fcntl.LOCK_EX)


def write_private(path: Path, text: str) -> None:
    """Atomic write, owner-only (0600) from the first byte: never a moment of wider permissions.

    ``mkstemp`` creates the file 0600 itself; ``os.replace`` keeps that mode on the final path.
    """
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)
        raise


def generate_key() -> str:
    """A new ENZO_VAULT_KEY value."""
    return _b64e(secrets.token_bytes(KEY_BYTES))


def open_vault(config_dir: Path, vault_key: str | None, *, make_key: bool = False) -> Vault:
    """ENZO_VAULT_KEY → encrypted file; else the key file ``vault.key`` → encrypted file; else a
    real OS keychain; else, with ``make_key`` and nothing saved yet, a new ``vault.key`` (owner-
    only, with a warning: a machine with no keychain, such as Linux or WSL); else refuse. Never
    plaintext."""
    vault_key = vault_key or read_key_file(config_dir)
    if vault_key:
        return EncryptedFileVault(config_dir / "vault.json", parse_key(vault_key))
    backend = keyring.get_keyring()
    if _is_secure(backend):
        return KeyringVault(backend)
    if make_key and not _saved_elsewhere(config_dir):
        return EncryptedFileVault(config_dir / "vault.json", parse_key(_make_key(config_dir)))
    msg = (
        "no secure place for credentials: this machine has no OS keychain. "
        "Set ENZO_VAULT_KEY (generate one with: enzo-server --new-vault-key), keep it secret."
    )
    if make_key:
        msg += (
            " Enzo did not make a key file itself because connections are already saved "
            "somewhere it cannot open now (a keychain that is not running, or a vault.json "
            "whose key is missing)."
        )
    raise VaultUnavailableError(msg)


def makes_key_on_start(config_dir: Path, vault_key: str | None) -> bool:
    """Whether the gateway's first start makes ``vault.key`` itself: no key set or saved, no real
    keychain, and nothing saved that a new key would hide (see ``open_vault``)."""
    return (
        not vault_key
        and not (config_dir / KEY_FILE).exists()
        and not _is_secure(keyring.get_keyring())
        and not _saved_elsewhere(config_dir)
    )


def _saved_elsewhere(config_dir: Path) -> bool:
    """Credentials Enzo saved before but cannot open now: a ``vault.json`` with no key, or a
    connection list whose secrets are in a keychain that is not running. A new key would hide
    them, so none is made."""
    if (config_dir / "vault.json").exists():
        return True
    try:
        index = json.loads((config_dir / "connections.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(index, dict) and bool(index)


def _make_key(config_dir: Path) -> str:
    """A new ``vault.key`` for a machine with no keychain, said once in the log. Two starts at
    once share one key: the second reads the file the first made."""
    private_dir(config_dir)
    try:
        path = create_key_file(config_dir)
    except FileExistsError:
        made = read_key_file(config_dir)
        if made is None:
            raise
        return made
    log.warning(MADE_KEY_WARNING.format(path=path))
    return path.read_text(encoding="utf-8").strip()


def parse_key(text: str) -> bytes:
    """A vault key's bytes. A key that is not one (a typo, a cut-off paste) says so, rather than
    stopping Enzo with a traceback."""
    try:
        key = base64.urlsafe_b64decode(text.strip().encode())
    except (binascii.Error, ValueError):
        key = b""
    if len(key) != KEY_BYTES:
        msg = (
            "the vault key (ENZO_VAULT_KEY or vault.key) is not a valid key: it should be the "
            f"{KEY_BYTES}-byte value that enzo-server --new-vault-key prints"
        )
        raise VaultUnavailableError(msg)
    return key


def read_key_file(config_dir: Path) -> str | None:
    """The key in ``vault.key``, or None when there is none. A key other users of the computer
    could read is refused, as ssh refuses such a private key."""
    path = config_dir / KEY_FILE
    try:
        mode = path.stat().st_mode
    except FileNotFoundError:
        return None
    if mode & 0o077:
        msg = f"{path} can be read by other users of this computer. Fix it with: chmod 600 {path}"
        raise VaultUnavailableError(msg)
    return path.read_text(encoding="utf-8").strip() or None


def create_key_file(config_dir: Path) -> Path:
    """A new key in ``vault.key`` (owner-only from the first byte). Never replaces one."""
    path = config_dir / KEY_FILE
    if path.exists():
        msg = f"{path} exists already"
        raise FileExistsError(msg)
    write_private(path, generate_key() + "\n")
    return path


def _is_secure(backend: keyring.backend.KeyringBackend) -> bool:
    module = type(backend).__module__
    if module.startswith(("keyring.backends.fail", "keyring.backends.null", "keyrings.alt")):
        return False  # "alt" backends include plaintext files
    return float(backend.priority) >= 1


def _b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode()


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text.encode())
