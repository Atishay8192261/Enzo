"""Which AI a real test may use: the ChatGPT sign-in of the Enzo on this computer, or an AI that
runs on this computer. Nothing here can be billed per token.

A local AI is any model server with OpenAI's Responses API. ``ENZO_BRAINS_CONFIG`` names a brains
file whose models have a ``base_url`` on this computer; every test then uses it, unchanged.

``REAL_TESTS_SIGNED_IN`` names the settings folder of an Enzo made for tests, with its own
``vault.key``, where the person signed in with Google or Tavily for them. Only the few tests that
need the real thing read it. The Enzo they use every day is never read for it.
"""

import json
import os
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import httpx2
from pydantic import SecretStr

from enzo.accounts.chatgpt import host_id
from enzo.accounts.check import check_api_key
from enzo.accounts.google import GoogleClient
from enzo.accounts.service import AccountsService
from enzo.accounts.shipped import shipped_google
from enzo.accounts.store import ApiKeyCredential, CredentialStore, GoogleCredential, _IndexEntry
from enzo.accounts.vault import KEY_FILE, Vault, open_vault
from enzo.brain.config import BrainsConfig, load_config
from enzo.config import Settings
from enzo.gateway.connections import SERVICES
from tests.real.gemini import METERED

#: Set while a scripted AI answers.
SCRIPTED = "REAL_TESTS_SCRIPTED"
#: The settings folder of the Enzo that was signed in for tests.
SIGNED_IN = "REAL_TESTS_SIGNED_IN"
HERE = ("localhost", "127.0.0.1", "::1")


class SharedVault:
    """The user's vault, with everything but the model's sign-in and web search out of reach.
    A renewed sign-in is written back (its old one stops working); nothing is ever deleted."""

    def __init__(self, vault: Vault, shared: tuple[str, ...] = ("openai", "tavily")) -> None:
        self._own: dict[str, str] = {}
        #: What is read, and renewed, where the person signed in.
        self.shared = {f"provider:{p}": vault for p in shared}
        if "openai" in shared:
            self.shared["record:chatgpt-registration"] = vault

    def get(self, name: str) -> str | None:
        return self.shared[name].get(name) if name in self.shared else self._own.get(name)

    def set(self, name: str, value: str) -> None:
        if name in self.shared:
            self.shared[name].set(name, value)
        else:
            self._own[name] = value

    def delete(self, name: str) -> None:
        self._own.pop(name, None)


class SharedStore(CredentialStore):
    """The connections a test sees: the shared ones, and what it connects itself. The list is a
    copy in memory: a test that connects or disconnects something never changes the person's."""

    def __init__(
        self, vault: SharedVault, index_path: Path, shared: tuple[str, ...] = ("openai", "tavily")
    ) -> None:
        super().__init__(vault, index_path)
        self._secrets = vault
        self._list = {p: e for p, e in super()._index().items() if p in shared}

    def borrow(self, other: CredentialStore, provider: str, *records: str) -> None:
        """A sign-in made for tests, in another Enzo's folder: read, and renewed, there."""
        if entry := other._index().get(provider):
            self._list[provider] = entry
            for name in (f"provider:{provider}", *(f"record:{r}" for r in records)):
                self._secrets.shared[name] = other.vault

    @contextmanager
    def without(self, provider: str) -> Iterator[None]:
        """As if the person had no account there."""
        name = f"provider:{provider}"
        had, where = self._list.pop(provider, None), self._secrets.shared.pop(name, None)
        try:
            yield
        finally:
            if had is not None:
                self._list[provider] = had
            if where is not None:
                self._secrets.shared[name] = where

    def _index(self) -> dict[str, _IndexEntry]:
        return dict(self._list)

    def _save(self, index: dict[str, _IndexEntry]) -> None:
        self._list = dict(index)


@dataclass(frozen=True)
class SignIn:
    config: BrainsConfig
    #: The brains file Enzo itself must read too; None: the one shipped with it.
    brains_file: Path | None
    #: The model on this computer, by the name its server knows; None: ChatGPT.
    local: str | None
    #: It can look at pictures.
    sees: bool
    web: bool
    store: SharedStore
    host: str
    #: The AI is not here: a meter is, on the way to it (gemini.py).
    metered: bool = False
    #: Whose Google app the sign-in for tests was made with.
    google: GoogleClient | None = None

    def accounts(self, http: httpx2.AsyncClient) -> AccountsService:
        made = AccountsService(self.config, self.store, check_api_key, services=SERVICES)
        if self.local is None:
            made.enable_chatgpt(self.host, http)
        if "google" in self.store.connections():
            made.enable_google(http, configured=self.google, shipped=shipped_google())
        return made

    def google_problem(self) -> str:
        """Why the person's own Google can't be used here ("" when it can)."""
        found = self.store.credential("google")
        if not isinstance(found, GoogleCredential):
            return f"no Google sign-in made for tests ({SIGNED_IN}, see docs/evals.md)"
        kept = json.loads(self.store.record("google-client") or "{}").get("client_id")
        app = self.google or shipped_google()
        if (kept or (app.client_id if app else None)) != found.client_id:
            return "that Google sign-in was made with another Google app than this Enzo has"
        return "" if found.email else "the Google sign-in does not say whose it is"

    def factory(self, http: httpx2.AsyncClient) -> Callable[[], AccountsService]:
        return lambda: self.accounts(http)


def _for_tests(store: SharedStore, *, google: bool) -> None:
    folder = os.environ.get(SIGNED_IN)
    if not folder:
        return
    where = Path(folder).expanduser()
    if not (where / KEY_FILE).is_file():
        # Without its own key it would be this computer's keychain: the person's everyday Enzo.
        sys.exit(f"{SIGNED_IN}: {where} has no {KEY_FILE}, so it is not an Enzo made for tests.")
    theirs = CredentialStore(open_vault(where, None), where / "connections.json")
    store.borrow(theirs, "tavily")
    if google:
        store.borrow(theirs, "google", "google-client")


def sign_in(*, google: bool = False) -> SignIn:
    """Read once, before a test clears this Enzo's settings from the environment. ``google``: with
    the person's own Google, if they signed in for tests."""
    mine = Settings()
    config = load_config(mine.brains_config)
    local = {n: b for n, b in config.brains.items() if urlsplit(b.base_url or "").hostname in HERE}
    key = mine.vault_key.get_secret_value() if mine.vault_key else None
    # With a local AI the ChatGPT sign-in is not even in reach.
    shared = ("tavily",) if local else ("openai", "tavily")
    store = SharedStore(
        SharedVault(open_vault(mine.config_dir, key), shared),
        mine.config_dir / "connections.json",
        shared,
    )
    _for_tests(store, google=google)
    if local:
        for provider in {b.provider_name for b in local.values()}:
            away = [
                n for n, b in config.brains.items()
                if b.provider_name == provider and n not in local
            ]  # fmt: skip
            if away:
                sys.exit(
                    f"{mine.brains_config}: {', '.join(away)} would leave this computer. Give each "
                    f"{provider} model the local base_url, or take it out."
                )
            # A server on this computer asks for no key, and Enzo wants one.
            store.connect(provider, ApiKeyCredential(api_key=SecretStr("on-this-computer")))
    else:
        openai = store.connections().get("openai")
        if openai is None or openai.method != "chatgpt":
            sys.exit("Sign in with ChatGPT in Enzo first (an API key would be billed per token).")
    return SignIn(
        config=config,
        brains_file=mine.brains_config if local else None,
        local=", ".join(sorted({b.model for b in local.values()})) or None,
        sees=not local or any(config.sees(n) for n in local),
        web="tavily" in store.connections(),
        store=store,
        host=host_id(mine.config_dir),
        metered=bool(os.environ.get(METERED)),
        google=GoogleClient(
            client_id=mine.google_client_id, client_secret=mine.google_client_secret
        )
        if mine.google_client_id
        else None,
    )


def which_ai(model: str) -> str:
    """What to print above a result: a scripted AI, or one here, is never passed off as ChatGPT."""
    if os.environ.get(SCRIPTED):
        return "SCRIPTED AI, PROVES NOTHING ABOUT ENZO"
    if os.environ.get(METERED):
        return f"REAL AI ({model}, on the person's Google credit)"
    if file := Settings().brains_config:
        return f"REAL AI ON THIS COMPUTER ({load_config(file).brains[model].model})"
    return f"REAL AI ({model})"


def clear_settings() -> None:
    """None of this computer's Enzo's own addresses, folders or keys reach a test's Enzo."""
    for name in [n for n in os.environ if n.startswith("ENZO_")]:
        del os.environ[name]
    os.environ["ENZO_UPDATE_CHECK"] = "off"
    # A test's Enzo must not put its backups among the person's own in ~/Enzo-backups.
    os.environ["ENZO_AUTO_BACKUP"] = "off"
