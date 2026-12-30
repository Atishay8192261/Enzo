"""Provider connections: secrets in the vault, a non-secret index for listing (§11.2, §8.2)."""

import asyncio
import fcntl
import json
import os
import time
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, TypeAdapter

from enzo.accounts.vault import Vault, locked, write_private
from enzo.brain.errors import ProviderTimeoutError

type Method = Literal["api_key", "chatgpt", "google", "github", "tavily"]


class ApiKeyCredential(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    method: Literal["api_key"] = "api_key"
    api_key: SecretStr = Field(min_length=8)

    def secret_json(self) -> str:
        return json.dumps({"method": self.method, "api_key": self.api_key.get_secret_value()})


class ChatGPTCredential(BaseModel):
    """Signed in with ChatGPT: OAuth tokens that let Enzo use the user's ChatGPT plan (ADR 0013)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    method: Literal["chatgpt"] = "chatgpt"
    #: The client OpenAI issued to this user on first sign-in (public: no secret exists).
    client_id: str = Field(min_length=1)
    #: The verified ID token's subject: the account this registration belongs to.
    subject: str = Field(min_length=1)
    email: str | None = None
    id_token: SecretStr
    access_token: SecretStr
    refresh_token: SecretStr
    scopes: tuple[str, ...]
    expires_at: datetime

    def secret_json(self) -> str:
        tokens = {"id_token", "access_token", "refresh_token"}
        return json.dumps(
            {
                **self.model_dump(mode="json", exclude=tokens),
                "id_token": self.id_token.get_secret_value(),
                "access_token": self.access_token.get_secret_value(),
                "refresh_token": self.refresh_token.get_secret_value(),
            }
        )


class GoogleCredential(BaseModel):
    """Signed in with Google: OAuth tokens for Gmail and Google Calendar (ADR 0026)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    method: Literal["google"] = "google"
    #: The OAuth client that issued the tokens: renewing them needs the same one.
    client_id: str = Field(min_length=1)
    #: The Google account (the ID token's subject).
    subject: str = Field(min_length=1)
    email: str | None = None
    access_token: SecretStr
    refresh_token: SecretStr
    #: What the user allowed on Google's consent screen (they can untick some).
    scopes: tuple[str, ...]
    expires_at: datetime

    def secret_json(self) -> str:
        return json.dumps(
            {
                **self.model_dump(mode="json", exclude={"access_token", "refresh_token"}),
                "access_token": self.access_token.get_secret_value(),
                "refresh_token": self.refresh_token.get_secret_value(),
            }
        )


class GitHubCredential(BaseModel):
    """Signed in with GitHub: OAuth tokens with optional rotation (ADR 0073, ADR 0127)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    method: Literal["github"] = "github"
    #: The OAuth App client ID that issued the tokens: refreshing needs the same one.
    client_id: str = Field(min_length=1)
    #: The validated GitHub login from GET /user.
    login: str = Field(min_length=1)
    access_token: SecretStr
    refresh_token: SecretStr | None = None
    scopes: tuple[str, ...] = ()
    expires_at: datetime | None = None
    refresh_expires_at: datetime | None = None
    #: How the user signed in: tokens from GitHub's own page ("browser") are renewed with the
    #: app's client secret, ones from a typed code without it. Saved before ADR 0127: a code.
    flow: Literal["browser", "device"] = "device"

    def secret_json(self) -> str:
        tokens = {"access_token", "refresh_token"}
        if self.flow == "device":  # an older Enzo reads this one as it always did
            tokens.add("flow")
        out = self.model_dump(mode="json", exclude=tokens)
        out["access_token"] = self.access_token.get_secret_value()
        if self.refresh_token is not None:
            out["refresh_token"] = self.refresh_token.get_secret_value()
        return json.dumps(out)


class TavilyCredential(BaseModel):
    """Signed in with Tavily through its MCP server (ADR 0114): the tokens and the registered
    client, as the MCP sign-in code keeps them (one JSON text)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    method: Literal["tavily"] = "tavily"
    session: SecretStr

    def secret_json(self) -> str:
        return json.dumps({"method": self.method, "session": self.session.get_secret_value()})


type Credential = Annotated[
    ApiKeyCredential | ChatGPTCredential | GoogleCredential | GitHubCredential | TavilyCredential,
    Field(discriminator="method"),
]
_CREDENTIAL: TypeAdapter[Credential] = TypeAdapter(Credential)


class _IndexEntry(BaseModel):
    """Non-secret facts about one connection, validated when read back."""

    model_config = ConfigDict(extra="forbid")
    method: Method
    connected_at: datetime
    #: Shown to the user to tell accounts apart, e.g. the ChatGPT account's email.
    label: str | None = None
    #: Models this account may use, when the provider lists them per account (a ChatGPT plan).
    models: list[str] | None = None
    #: What a sign-in allows (e.g. Google's granted scopes): not secret, shown in the app.
    scopes: list[str] | None = None


_INDEX: TypeAdapter[dict[str, _IndexEntry]] = TypeAdapter(dict[str, _IndexEntry])


@dataclass(frozen=True, slots=True)
class Connection:
    """What may be shown about a connection: never the secret."""

    provider: str
    method: Method
    connected_at: datetime
    label: str | None = None
    models: tuple[str, ...] | None = None
    scopes: tuple[str, ...] | None = None


class CredentialStore:
    def __init__(self, vault: Vault, index_path: Path) -> None:
        self._vault = vault
        self._index_path = index_path

    @property
    def vault(self) -> Vault:
        """The vault itself, for secrets that are not a provider's account (a connector's key)."""
        return self._vault

    def lock_path(self, name: str) -> Path:
        """A lock file next to the index, for work only one process may do at a time."""
        return self._index_path.with_name(f".{name}.lock")

    def connect(
        self,
        provider: str,
        credential: Credential,
        *,
        label: str | None = None,
        models: Sequence[str] | None = None,
        scopes: Sequence[str] | None = None,
    ) -> Connection:
        self._vault.set(_entry(provider), credential.secret_json())
        connection = Connection(
            provider,
            credential.method,
            datetime.now(UTC),
            label,
            None if models is None else tuple(models),
            None if scopes is None else tuple(scopes),
        )
        with locked(self._index_path):
            index = self._index()
            index[provider] = _IndexEntry(
                method=connection.method,
                connected_at=connection.connected_at,
                label=label,
                models=None if models is None else list(models),
                scopes=None if scopes is None else list(scopes),
            )
            self._save(index)
        return connection

    def set_models(self, provider: str, models: Sequence[str]) -> None:
        with locked(self._index_path):
            index = self._index()
            entry = index.get(provider)
            if entry is not None:
                index[provider] = entry.model_copy(update={"models": list(models)})
                self._save(index)

    def set_scopes(self, provider: str, scopes: Sequence[str]) -> None:
        with locked(self._index_path):
            index = self._index()
            entry = index.get(provider)
            if entry is not None:
                index[provider] = entry.model_copy(update={"scopes": list(scopes)})
                self._save(index)

    def replace(self, provider: str, credential: Credential) -> None:
        """New secrets for an existing connection (e.g. refreshed tokens); the index stays."""
        self._vault.set(_entry(provider), credential.secret_json())

    def record(self, name: str) -> str | None:
        """A secret record that is not a connection (e.g. a sign-in registration)."""
        return self._vault.get(f"record:{name}")

    def keep_record(self, name: str, value: str) -> None:
        self._vault.set(f"record:{name}", value)

    def forget_record(self, name: str) -> None:
        self._vault.delete(f"record:{name}")

    def disconnect(self, provider: str) -> None:
        self._vault.delete(_entry(provider))
        with locked(self._index_path):
            index = self._index()
            if index.pop(provider, None) is not None:
                self._save(index)

    def credential(self, provider: str) -> Credential | None:
        """The secret of a connection the index names, and of no other: a secret left in the vault,
        or saved there by another copy of Enzo on this computer, is not connected here."""
        if provider not in self._index():
            return None
        raw = self._vault.get(_entry(provider))
        return None if raw is None else _CREDENTIAL.validate_json(raw)

    def api_key(self, provider: str) -> str | None:
        credential = self.credential(provider)
        if not isinstance(credential, ApiKeyCredential):
            return None
        return credential.api_key.get_secret_value()

    def connections(self) -> dict[str, Connection]:
        return {
            p: Connection(
                p,
                e.method,
                e.connected_at,
                e.label,
                None if e.models is None else tuple(e.models),
                None if e.scopes is None else tuple(e.scopes),
            )
            for p, e in self._index().items()
        }

    def _index(self) -> dict[str, _IndexEntry]:
        try:
            return _INDEX.validate_json(self._index_path.read_bytes())
        except FileNotFoundError:
            return {}

    def _save(self, index: dict[str, _IndexEntry]) -> None:
        write_private(
            self._index_path, _INDEX.dump_json(index, indent=2, exclude_none=True).decode()
        )


def _entry(provider: str) -> str:
    return f"provider:{provider}"


#: How long a renewal waits for another process's renewal to finish.
LOCK_WAIT_S = 30.0


@asynccontextmanager
async def held(
    path: Path,
    wait_s: float = LOCK_WAIT_S,
    *,
    provider: str = "openai",
    label: str = "ChatGPT",
) -> AsyncIterator[None]:
    """An exclusive lock on ``path`` shared by every process (``flock``), waited for without
    blocking the event loop. It is released when the holder exits, even if it crashes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        deadline = time.monotonic() + wait_s
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() > deadline:
                    msg = (
                        f"Another Enzo process is renewing the {label} sign-in and has not finished"
                    )
                    raise ProviderTimeoutError(msg, provider=provider, model="") from None
                await asyncio.sleep(0.05)
        try:
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)
