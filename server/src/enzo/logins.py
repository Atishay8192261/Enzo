"""The login vault (ADR 0093): sign-in details kept under a passphrase, for the browser to fill.

A separate store from ``accounts/vault.py``: that one unlocks by itself, this one only with the
user's passphrase. The key lives in memory, is never written, and is dropped after a restart, 15
idle minutes or "Lock now". A password leaves here only as ``reveal``'s return value, for code
to type into the page: it is never logged, listed or put in a message.
"""

import base64
import json
import logging
import secrets
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id

from enzo.accounts.vault import write_private
from enzo.paths import private_dir

log = logging.getLogger(__name__)

FILE = "logins.vault"
MIN_PASSPHRASE = 12
MAX_WRONG = 5
LOCKOUT_S = 60.0
IDLE_S = 15 * 60.0
#: Sealed with the key, so a wrong passphrase is told apart from a damaged file.
CHECK_PLAIN = b"enzo-logins-v1"
CHECK_AAD = b"check"
_PORTS = {"http": 80, "https": 443}
#: How a saved login signs in. Only "password" keeps a secret here; the others are the site's own
#: button or a code it sends, which the user (or a click they approve) finishes.
type Method = Literal["password", "google", "microsoft", "email_code"]
METHODS: tuple[Method, ...] = ("password", "google", "microsoft", "email_code")
_METHOD_WORDS = {
    "google": "with Google",
    "microsoft": "with Microsoft",
    "email_code": "with a code the site emails",
}


class LoginsError(Exception):
    """Why a vault step was refused, in plain words for the user (and the brain)."""

    def __init__(self, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True, slots=True)
class KdfParams:
    """Argon2id: OWASP asks for 46 MiB and 1 pass at least; this is 64 MiB and 3 passes."""

    iterations: int = 3
    lanes: int = 4
    memory_cost: int = 65536  # KiB


@dataclass(frozen=True, slots=True)
class Login:
    """What may be shown: never the password."""

    id: str
    site: str
    username: str
    method: Method = "password"


def origin_of(url: str) -> str | None:
    """``scheme://host[:port]`` lowercased, the default port left out; None for anything but an
    http(s) address. Equal origins are the only match: no subdomain, port or scheme is covered."""
    try:
        parts = urlsplit(url.strip())
        scheme, host, port = parts.scheme.lower(), parts.hostname, parts.port
    except ValueError:
        return None
    if scheme not in _PORTS or not host:
        return None
    shown = f"[{host}]" if ":" in host else host
    return f"{scheme}://{shown}" + (f":{port}" if port and port != _PORTS[scheme] else "")


class LoginVault:
    def __init__(
        self,
        path: Path,
        *,
        clock: Callable[[], float] = time.monotonic,
        params: KdfParams = KdfParams(),
    ) -> None:
        self._path = path
        self._clock = clock
        self._params = params
        self._mutex = threading.RLock()
        self._key: bytes | None = None
        self._used = 0.0
        self._wrong = 0
        self._refused_until = 0.0

    # -- state ------------------------------------------------------------------------------

    @property
    def set_up(self) -> bool:
        return self._path.exists()

    @property
    def unlocked(self) -> bool:
        with self._mutex:
            if self._key is not None and self._clock() - self._used >= IDLE_S:
                self._forget("idle")
            return self._key is not None

    def logins(self) -> list[Login]:
        """Every saved login. Needs no key: only the password is sealed."""
        return [_login(e) for e in self._read()["logins"]]

    def for_site(self, origin: str | None) -> list[Login]:
        return [] if origin is None else [x for x in self.logins() if x.site == origin]

    # -- steps ------------------------------------------------------------------------------

    def setup(self, passphrase: str) -> None:
        with self._mutex:
            if self.set_up:
                msg = "a login vault already exists; delete its file to start a new one"
                raise LoginsError(msg)
            if len(passphrase) < MIN_PASSPHRASE:
                msg = f"the passphrase needs at least {MIN_PASSPHRASE} characters"
                raise LoginsError(msg, 422)
            salt = secrets.token_bytes(16)
            key = self._derive(passphrase, salt, self._params)
            doc = {
                "format": 1,
                "kdf": {
                    "name": "argon2id",
                    "salt": _b64e(salt),
                    "iterations": self._params.iterations,
                    "lanes": self._params.lanes,
                    "memory_cost": self._params.memory_cost,
                    "length": len(key),
                },
                "check": _seal(key, CHECK_PLAIN, CHECK_AAD),
                "logins": [],
            }
            self._write(doc)
            self._open(key)
            log.info("login vault set up")

    def unlock(self, passphrase: str) -> None:
        with self._mutex:
            now = self._clock()
            if now < self._refused_until:
                wait = int(self._refused_until - now) + 1
                msg = f"too many wrong passphrases: try again in {wait} seconds"
                raise LoginsError(msg, 429)
            if not self.set_up:
                msg = "there is no login vault yet: set one up first"
                raise LoginsError(msg)
            doc = self._read()
            try:
                kdf = doc["kdf"]
                params = KdfParams(kdf["iterations"], kdf["lanes"], kdf["memory_cost"])
                key = self._derive(passphrase, _b64d(kdf["salt"]), params, kdf["length"])
                sealed = doc["check"]
                opened = _open(key, sealed, CHECK_AAD)
            except (KeyError, TypeError, ValueError) as exc:
                raise _damaged() from exc
            if opened is None:
                self._wrong += 1
                log.info("login vault: wrong passphrase (%d in a row)", self._wrong)
                if self._wrong >= MAX_WRONG:
                    self._refused_until = now + LOCKOUT_S
                    self._wrong = 0
                    log.warning("login vault: unlocking refused for %d seconds", LOCKOUT_S)
                msg = "that is not the vault passphrase"
                raise LoginsError(msg, 403)
            self._wrong = 0
            self._open(key)
            log.info("login vault unlocked")

    def lock(self) -> None:
        with self._mutex:
            if self._key is not None:
                self._forget("locked")

    def add(self, site: str, username: str, password: str, method: Method = "password") -> Login:
        """A "password" login seals its password; any other method keeps none."""
        with self._mutex:
            key = self._need_key()
            origin = origin_of(site)
            if origin is None:
                msg = "the site must be an http or https address, like https://example.com"
                raise LoginsError(msg, 422)
            if method not in METHODS:
                msg = f"the sign-in method must be one of: {', '.join(METHODS)}"
                raise LoginsError(msg, 422)
            if (method == "password") != bool(password):
                msg = (
                    "a password login needs its password"
                    if method == "password"
                    else f"a login that signs in {_METHOD_WORDS[method]} keeps no password"
                )
                raise LoginsError(msg, 422)
            doc = self._read()
            login = Login(uuid.uuid4().hex, origin, username, method)
            entry: dict[str, Any] = {
                "id": login.id,
                "site": login.site,
                "username": login.username,
            }
            if method == "password":
                entry |= _seal(key, password.encode(), _aad(login))
            else:
                entry["method"] = method
            doc["logins"].append(entry)
            self._write(doc)
            self._used = self._clock()
            log.info("login %s added for %s", login.id, login.site)
            return login

    def delete(self, login_id: str) -> bool:
        """Works while locked: forgetting a login needs no key."""
        with self._mutex:
            doc = self._read()
            kept = [e for e in doc["logins"] if e["id"] != login_id]
            if len(kept) == len(doc["logins"]):
                return False
            doc["logins"] = kept
            self._write(doc)
            log.info("login %s deleted", login_id)
            return True

    def reveal(self, login_id: str) -> tuple[Login, str]:
        """The login and its password, for code to type into the page. Nothing else calls this."""
        with self._mutex:
            key = self._need_key()
            entry = next((e for e in self._read()["logins"] if e["id"] == login_id), None)
            if entry is None:
                msg = "there is no such saved login"
                raise LoginsError(msg, 404)
            login = _login(entry)
            if login.method != "password":
                raise no_password(login)
            try:
                plain = _open(key, entry, _aad(login))
            except (KeyError, TypeError, ValueError) as exc:
                raise _damaged() from exc
            if plain is None:
                raise _damaged()
            self._used = self._clock()
            return login, plain.decode()

    # -- inside -----------------------------------------------------------------------------

    def _need_key(self) -> bytes:
        if not self.unlocked or self._key is None:
            msg = "the login vault is locked: unlock it with your passphrase first"
            raise LoginsError(msg, 423)
        return self._key

    def _open(self, key: bytes) -> None:
        self._key = key
        self._used = self._clock()

    def _forget(self, why: str) -> None:
        self._key = None
        log.info("login vault %s", why)

    @staticmethod
    def _derive(passphrase: str, salt: bytes, p: KdfParams, length: int = 32) -> bytes:
        kdf = Argon2id(
            salt=salt,
            length=length,
            iterations=p.iterations,
            lanes=p.lanes,
            memory_cost=p.memory_cost,
        )
        return kdf.derive(passphrase.encode())

    def _read(self) -> dict[str, Any]:
        try:
            doc = json.loads(self._path.read_text(encoding="utf-8"))
            if doc["format"] != 1 or not isinstance(doc["logins"], list):
                raise _damaged()
        except FileNotFoundError:
            return {"logins": []}
        except (ValueError, KeyError, TypeError, OSError) as exc:
            raise _damaged() from exc
        if not all(
            isinstance(e, dict)
            and {"id", "site", "username"} <= e.keys()
            and e.get("method", "password") in METHODS
            for e in doc["logins"]
        ):
            raise _damaged()
        parsed: dict[str, Any] = doc
        return parsed

    def _write(self, doc: dict[str, Any]) -> None:
        private_dir(self._path.parent)
        write_private(self._path, json.dumps(doc, indent=2))


def no_password(login: Login) -> LoginsError:
    """Why a login that signs in another way has nothing to fill, and what to do instead."""
    msg = (
        f"the saved login for {login.site} signs in {_METHOD_WORDS[login.method]}, so there is "
        "no password to fill: use the site's own sign-in button for it (the click asks the user "
        "first)"
    )
    return LoginsError(msg, 409)


def _login(entry: dict[str, Any]) -> Login:
    return Login(entry["id"], entry["site"], entry["username"], entry.get("method", "password"))


def _aad(login: Login) -> bytes:
    return f"{login.id}\n{login.site}\n{login.username}".encode()


def _seal(key: bytes, plain: bytes, aad: bytes) -> dict[str, str]:
    nonce = secrets.token_bytes(12)
    return {"nonce": _b64e(nonce), "data": _b64e(AESGCM(key).encrypt(nonce, plain, aad))}


def _open(key: bytes, sealed: dict[str, str], aad: bytes) -> bytes | None:
    """The plaintext, or None when the key or the associated data do not match."""
    try:
        return AESGCM(key).decrypt(_b64d(sealed["nonce"]), _b64d(sealed["data"]), aad)
    except InvalidTag:
        return None


def _damaged() -> LoginsError:
    return LoginsError("the login vault file is damaged: it cannot be read", 500)


def _b64e(raw: bytes) -> str:
    return base64.b64encode(raw).decode()


def _b64d(text: str) -> bytes:
    return base64.b64decode(text, validate=True)
