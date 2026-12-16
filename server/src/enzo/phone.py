"""Phone pings through ntfy (EZ-20, ADR 0083): the phone hears that Enzo has something, never what.

Off until the user turns it on. The topic is a random secret kept in the vault: whoever knows it
can read the pings, so it never goes into a file or a log. A ping is one of three fixed phrases,
chosen from the kind of notification, never from its words, so the relay (``ntfy.sh`` by default,
or the user's own server) learns nothing private. Reports wait out quiet hours as the desktop's
do; the same phrase is not sent twice within two minutes.
"""

import json
import logging
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import httpx2

from enzo.accounts.vault import Vault
from enzo.paths import private_dir
from enzo.schedule.notify import WAITING_TITLE, Notify

log = logging.getLogger("enzo.phone")

#: In Enzo's settings folder, next to quiet.json. Holds no secret: the topic is in the vault.
PHONE_FILE = "phone.json"
VAULT_NAME = "ntfy-topic"
DEFAULT_SERVER = "https://ntfy.sh"
TEST_PING = "Enzo test ping"
#: The same phrase again within this many seconds is held back: a burst is one ping.
HOLD_S = 120.0
TIMEOUT_S = 10.0

type Kind = Literal["reminder", "waiting", "update"]

WORDS: dict[Kind, str] = {
    "reminder": "Enzo has a reminder",
    "waiting": "An approval is waiting",
    "update": "Enzo has an update",
}
_LOCAL = frozenset({"localhost", "127.0.0.1", "::1"})


class PhoneError(ValueError):
    """Why the phone could not be set up, in words for the user."""


@dataclass(frozen=True, slots=True)
class PhoneState:
    on: bool
    server: str
    #: The secret topic, for the user to subscribe to; None while off.
    topic: str | None

    @property
    def subscribe(self) -> str | None:
        return f"{self.server}/{self.topic}" if self.topic else None


def kind_of(title: str) -> Kind:
    """A report's kind, from its title (set in code, never outside words)."""
    return "waiting" if title == WAITING_TITLE else "update"


def _server(text: str) -> str:
    """The relay's address, or why it cannot be one."""
    url = text.strip().rstrip("/")
    parts = urlsplit(url)
    host = parts.hostname or ""
    local = parts.scheme == "http" and host in _LOCAL
    if (
        (parts.scheme != "https" and not local)
        or not host
        or parts.username
        or parts.password
        or parts.path
        or parts.query
        or parts.fragment
    ):
        msg = (
            "An ntfy server is an https:// address (or http:// to this computer), like "
            "https://ntfy.example.com, with no path."
        )
        raise PhoneError(msg)
    return url


class Phone:
    def __init__(
        self,
        folder: Path,
        vault: Vault | None,
        http: httpx2.AsyncClient,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._path = folder / PHONE_FILE
        self._vault = vault
        self._http = http
        self._clock = clock
        #: When each phrase last went out (monotonic seconds).
        self._sent: dict[str, float] = {}

    def state(self) -> PhoneState:
        topic = self._vault.get(VAULT_NAME) if self._vault is not None else None
        return PhoneState(on=topic is not None, server=self._read_server(), topic=topic)

    def turn_on(self, server: str | None = None) -> PhoneState:
        if self._vault is None:
            msg = "There is no safe place for the phone's secret topic on this computer (no vault)."
            raise PhoneError(msg)
        url = _server(server) if server is not None else self._read_server()
        if self._vault.get(VAULT_NAME) is None:
            self._vault.set(VAULT_NAME, secrets.token_urlsafe(24))
        self._write_server(url)
        log.info("phone.on", extra={"own_server": url != DEFAULT_SERVER})
        return self.state()

    def turn_off(self) -> PhoneState:
        if self._vault is not None:
            self._vault.delete(VAULT_NAME)
        log.info("phone.off")
        return self.state()

    async def ping(self, kind: Kind) -> bool:
        """Tell the phone Enzo has something of this kind. True: the relay took it."""
        words = WORDS[kind]
        last = self._sent.get(words)
        now = self._clock()
        if last is not None and now - last < HOLD_S:
            return False
        sent = await self._post(words)
        if sent:
            self._sent[words] = now
        return sent

    async def test(self) -> bool:
        """A test ping, never held back."""
        return await self._post(TEST_PING)

    def alongside(self, local: Notify, kind: Callable[[str], Kind]) -> Notify:
        """``local`` (the desktop's notification), and a ping of the notification's kind."""

        async def notify(title: str, body: str) -> bool:
            shown = await local(title, body)
            pinged = await self.ping(kind(title))
            return shown or pinged

        return notify

    async def _post(self, words: str) -> bool:
        state = self.state()
        if state.subscribe is None:
            return False
        try:
            answer = await self._http.post(
                state.subscribe,
                content=words.encode(),
                headers={"Title": "Enzo"},
                timeout=TIMEOUT_S,
            )
        except httpx2.HTTPError as exc:  # never the address: it holds the topic
            log.warning("phone.failed", extra={"error": type(exc).__name__})
            return False
        if not answer.is_success:
            log.warning("phone.failed", extra={"status": answer.status_code})
            return False
        return True

    def _read_server(self) -> str:
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            return _server(raw["server"])
        except FileNotFoundError:
            return DEFAULT_SERVER
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            log.warning("phone.unreadable")
            return DEFAULT_SERVER

    def _write_server(self, url: str) -> None:
        path = private_dir(self._path.parent) / PHONE_FILE
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps({"server": url}) + "\n", encoding="utf-8")
        temp.replace(path)
