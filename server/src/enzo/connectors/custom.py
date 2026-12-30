"""MCP servers the user adds themselves (EZ-01, ADR 0062).

The user names a server and gives a URL (streamable HTTP) or a command (stdio), and optionally a
key. Before anything is saved Enzo connects, lists the tools and shows them; the user confirms.
The tools then work like GitHub's (ADR 0012): reads run only when the server marks them read-only,
everything else asks with its exact arguments, outputs are fenced, a rate limit or a rejected key
stops that server (§8.3).

What is kept: the config (name, URL or command, where the key goes) in ``mcp-servers.json`` in
the settings folder, never the key, which lives in the vault (ADR 0009). A stdio server runs with
the same small environment as ``run_command`` (never ``ENZO_*`` or another provider's key), plus
its own key if it has one, in its own process group and its own folder (never the Enzo folder,
which Enzo's file tools write), stopped when each use ends.

Only the user adds or removes a server, from the apps: no tool does it, so a page or a document
cannot plant one.
"""

import asyncio
import logging
import os
import re
from collections.abc import Collection, Sequence
from contextlib import AbstractAsyncContextManager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Self
from urllib.parse import urlsplit

import httpx2
import mcp_types
from mcp import Client
from mcp.client.auth import OAuthFlowError, OAuthRegistrationError
from mcp.client.stdio import StdioServerParameters, stdio_client
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, model_validator

from enzo import __version__, programs
from enzo.accounts.vault import Vault, write_private
from enzo.connectors.limits import limit_for
from enzo.connectors.mcp import (
    ClientFactory,
    ConnectorError,
    McpConnector,
    McpServer,
    http_transport,
    leaf,
    unreachable,
)
from enzo.paths import private_dir, state_dir
from enzo.redact import redact
from enzo.tools.focus import TOOLBOXES
from enzo.tools.registry import Tool
from enzo.tools.shell import PASSED_ENV

log = logging.getLogger("enzo.connectors.custom")

#: A server name: it prefixes its tools' names and names its toolbox.
NAME = re.compile(r"[a-z][a-z0-9-]{1,30}")
_HEADER = re.compile(r"[A-Za-z][A-Za-z0-9-]{0,63}")
_ENV = re.compile(r"[A-Z_][A-Z0-9_]{0,63}")
#: Names a user server may not take: Enzo's own toolboxes and connectors.
#: Gmail, Calendar and Drive name their tools gmail_*, calendar_*, drive_* (ADR 0026).
RESERVED = frozenset(
    {*TOOLBOXES, "ideas", "playbooks", "enzo", "load", "gmail", "calendar", "drive"}
)
#: Hosts plain http may reach: this computer only.
LOOPBACK = frozenset({"localhost", "127.0.0.1", "::1"})
#: How long connecting and listing may take before the user is told it failed.
LIST_TIMEOUT_S = 20.0


class CustomError(ValueError):
    """A server that cannot be added or used, in words the user can act on."""

    def __init__(self, message: str, *, temporary: bool = False, status: int | None = None) -> None:
        super().__init__(message)
        #: It may well work later as it is (the server is down, busy or out of reach).
        self.temporary = temporary
        #: The HTTP status behind it, if one.
        self.status = status


class ServerSpec(BaseModel):
    """What the user gives: a name, then a URL or a command (never both), and where a key goes."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(max_length=31)
    url: str | None = Field(default=None, max_length=2000)
    command: str | None = Field(default=None, max_length=500)
    args: list[str] = Field(default_factory=list, max_length=50)
    #: HTTP: the header that carries the key (default ``Authorization: Bearer <key>``).
    header: str | None = None
    #: stdio: the environment variable that carries the key.
    env: str | None = None
    #: HTTP: sign in to the server (OAuth) instead of pasting a key (ADR 0098).
    sign_in: bool = False

    @model_validator(mode="after")
    def _check(self) -> Self:
        if not NAME.fullmatch(self.name):
            msg = "a name is 2-31 lowercase letters, digits or dashes, starting with a letter"
            raise ValueError(msg)
        if (self.url is None) == (self.command is None):
            msg = "give either a URL or a command"
            raise ValueError(msg)
        if self.url is not None and not _safe_url(self.url):
            msg = "the URL must start with https:// (or http:// for this computer)"
            raise ValueError(msg)
        if self.url is not None and (self.args or self.env):
            msg = "arguments and an environment variable are for a command, not a URL"
            raise ValueError(msg)
        if self.command is not None and self.header:
            msg = "a header is for a URL, not a command"
            raise ValueError(msg)
        if self.sign_in and (self.url is None or self.header):
            msg = "signing in is for a URL, with no header: a command takes a key"
            raise ValueError(msg)
        if self.header is not None and not _HEADER.fullmatch(self.header):
            msg = "a header name is letters, digits and dashes"
            raise ValueError(msg)
        if self.env is not None and (not _ENV.fullmatch(self.env) or self.env.startswith("ENZO")):
            msg = "the variable name is capital letters, digits and _, and never ENZO_…"
            raise ValueError(msg)
        return self

    @property
    def label(self) -> str:
        return self.name.replace("-", " ").title()

    @property
    def where(self) -> str:
        """The URL or the command line, for the apps (never a key)."""
        return self.url or " ".join([self.command or "", *self.args])


def _safe_url(url: str) -> bool:
    """https anywhere; plain http only to this computer, so a key never crosses a network
    in the clear."""
    parts = urlsplit(url)
    if not parts.hostname or any(c.isspace() for c in url):
        return False
    if parts.scheme == "https":
        return True
    return parts.scheme == "http" and parts.hostname in LOOPBACK


class Saved(ServerSpec):
    has_key: bool = False
    added_at: datetime
    #: The tools the user saw as "only reads" when they added it: no other tool runs unasked.
    reads: list[str] = Field(default_factory=list)
    #: This installation: removed and added again under the same name, it is another, and an
    #: approval made for the old one does not carry over ("" for servers saved before this).
    installed: str = ""
    #: Tools the user turned off: never offered to the model, whatever the server lists. Left
    #: out of the file while empty, so an Enzo from before this field still reads the file.
    off: list[str] = Field(default_factory=list, exclude_if=lambda v: not v)


_SAVED: TypeAdapter[list[Saved]] = TypeAdapter(list[Saved])


class ToolInfo(BaseModel):
    name: str
    title: str
    #: Changes something (asks first) rather than only reading.
    changes: bool
    #: Offered to the model (the user can turn one off).
    on: bool = True


class CustomServers:
    """The user's servers: their configs in a file, their keys in the vault."""

    def __init__(self, path: Path, vault: Vault | None, *, reserved: frozenset[str]) -> None:
        self.path = path
        self._vault = vault
        #: Names a user server may not take: Enzo's own toolboxes and connectors.
        self.reserved = reserved

    def all(self) -> list[Saved]:
        """The saved servers; a CustomError if the file cannot be read, so nothing is written
        over servers that are there but unreadable (only a missing file is "none")."""
        try:
            return _SAVED.validate_json(self.path.read_bytes())
        except FileNotFoundError:
            return []
        except (OSError, ValidationError) as exc:
            log.warning("custom.unreadable", extra={"path": str(self.path)})
            why = type(exc).__name__ if isinstance(exc, OSError) else "it is not valid"
            msg = f"{self.path} could not be read ({why}): fix or move it, then try again"
            raise CustomError(msg) from None

    def get(self, name: str) -> Saved | None:
        return next((s for s in self.all() if s.name == name), None)

    def check_name(self, name: str) -> None:
        if name in self.reserved:
            msg = f"“{name}” is taken by Enzo's own tools: pick another name"
            raise CustomError(msg)
        if self.get(name) is not None:
            msg = f"there is already a connector called “{name}”: remove it first"
            raise CustomError(msg)

    def add(
        self, spec: ServerSpec, key: str | None, *, reads: Sequence[str] = (), installed: str = ""
    ) -> Saved:
        self.check_name(spec.name)
        check_key(spec, key)
        if key and self._vault is None:
            msg = "there is no safe place for its key on this computer (no vault)"
            raise CustomError(msg)
        saved = Saved(
            **spec.model_dump(),
            has_key=bool(key),
            added_at=datetime.now(UTC),
            reads=sorted(set(reads)),
            installed=installed,
        )
        if key and self._vault is not None:
            self._vault.set(_entry(spec.name), key)
        self._write([*self.all(), saved])
        log.info("custom.added", extra={"server": spec.name, "stdio": spec.command is not None})
        return saved

    def set_off(self, name: str, off: Sequence[str]) -> Saved | None:
        """Save which of its tools are off; None if there is no such server."""
        servers = self.all()
        found = next((s for s in servers if s.name == name), None)
        if found is None:
            return None
        found.off = sorted(set(off))
        self._write(servers)
        log.info("custom.tools_off", extra={"server": name, "count": len(found.off)})
        return found

    def remove(self, name: str) -> bool:
        kept = [s for s in self.all() if s.name != name]
        found = len(kept) != len(self.all())
        if found:
            self._write(kept)
        if self._vault is not None:
            self._vault.delete(_entry(name))
        log.info("custom.removed", extra={"server": name, "found": found})
        return found

    def key(self, name: str) -> str | None:
        """The pasted key, or a signed-in server's tokens (JSON, ADR 0098)."""
        return self._vault.get(_entry(name)) if self._vault is not None else None

    def keep(self, name: str, text: str) -> None:
        """Write a signed-in server's tokens to its vault entry."""
        if self._vault is None:
            msg = "there is no safe place for its sign-in on this computer (no vault)"
            raise CustomError(msg)
        self._vault.set(_entry(name), text)

    def discard(self, name: str) -> None:
        if self._vault is not None:
            self._vault.delete(_entry(name))

    def _write(self, servers: Sequence[Saved]) -> None:
        write_private(self.path, _SAVED.dump_json(list(servers), indent=2).decode())


def _entry(name: str) -> str:
    return f"connector:{name}"


def check_key(spec: ServerSpec, key: str | None) -> None:
    """A command has no default place for a key: it needs the variable it reads. A server is
    signed in to or given a key, not both."""
    if key and spec.sign_in:
        msg = "sign in or a key, not both"
        raise CustomError(msg)
    if key and spec.command is not None and not spec.env:
        msg = "a command gets its key in an environment variable: name it (--env NAME)"
        raise CustomError(msg)


def server_of(
    spec: ServerSpec, reads: Sequence[str] | None = None, *, pin: str | None = None
) -> McpServer:
    """Every tool the server lists; arguments it does not list are refused (§12.3). With
    ``reads``, only those may run unasked (what the user saw); a read's words are checked for
    private details, as the server is a third party (§12.5). ``pin``: this installation. A
    service Enzo only reads (ADR 0115) keeps to its allow list."""
    limit = limit_for(spec.url)
    return McpServer(
        name=spec.name,
        label=spec.label,
        allow=limit.allow if limit else None,
        strict=True,
        login=f"/connectors check {spec.name}",
        reconnect="sign in again with" if spec.sign_in else "reconnect with",
        reads=None if reads is None else frozenset(reads),
        check_reads=True,
        pin=pin,
    )


def child_env(spec: ServerSpec, key: str | None) -> dict[str, str]:
    """A stdio server's environment: run_command's allowlist, and its own key if it has one. Its
    program is looked for on this ``PATH``: only in folders no command may change."""
    env = {k: v for k in PASSED_ENV if (v := os.environ.get(k)) is not None}
    env["PATH"] = programs.short(env.get("PATH"))
    if key and spec.env:
        env[spec.env] = key
    return env


def run_folder() -> Path:
    """Where a command server runs: a private folder of its own, outside the Enzo folder. Enzo's
    file tools write the Enzo folder without asking, and a command reads its working folder on
    its own (``python -m`` imports a module from there first, ``npx`` runs a ``node_modules`` one
    first), so a file planted there must never decide what a server runs."""
    return state_dir() / "connectors"


def client_factory(
    spec: ServerSpec, key: str | None, *, cwd: Path | None = None, auth: httpx2.Auth | None = None
) -> ClientFactory:
    """``auth``: a sign-in (ADR 0098) that adds the server's token to each request."""
    info = mcp_types.Implementation(name="enzo", version=__version__)
    if spec.url is not None:
        headers: dict[str, str] = {}
        if key:
            header = spec.header or "Authorization"
            headers[header] = f"Bearer {key}" if header.lower() == "authorization" else key
        url = spec.url
        return lambda: Client(http_transport(url, headers, auth=auth), client_info=info)
    params = StdioServerParameters(
        command=spec.command or "",
        args=list(spec.args),
        env=child_env(spec, key),
        cwd=cwd,
    )

    def connect() -> Client:
        if cwd is not None:  # made on first use, readable by the user only
            private_dir(cwd)
        return Client(_stdio(params), client_info=info)

    return connect


def _stdio(params: StdioServerParameters) -> AbstractAsyncContextManager[Any]:
    # The server's own error output is not Enzo's log (JSON lines only, ADR 0019).
    return stdio_client(params, errlog=_devnull())


_NULL: list[Any] = []


def _devnull() -> Any:  # noqa: ANN401 - a text file object
    if not _NULL:
        _NULL.append(open(os.devnull, "w", encoding="utf-8"))  # noqa: SIM115 - kept open
    return _NULL[0]


async def list_tools(
    connector: McpConnector,
    key: str | None,
    *,
    wait_s: float = LIST_TIMEOUT_S,
) -> list[Tool[Any, Any]]:
    """Connect and list, or a CustomError in plain words (never holding the key). ``wait_s``:
    longer while a person signs in. A keyless server that asks for a sign-in says so."""
    label = connector.server.label
    try:
        async with asyncio.timeout(wait_s):
            return await connector.tools()
    except TimeoutError as exc:
        msg = f"{label} did not answer within {wait_s:.0f} seconds. Try again in a few minutes"
        raise CustomError(msg, temporary=True) from exc
    except ConnectorError as exc:
        if flow := _flow_failure(label, exc.__cause__, exc):
            raise flow from exc
        words = redact(str(exc), [key] if key else [])
        if exc.sign_in and not key:
            words += ". This server asks you to sign in: add it again with Sign in"
        raise CustomError(words, temporary=exc.temporary, status=exc.status) from exc
    except Exception as exc:  # the SDK wraps failures in exception groups
        if flow := _flow_failure(label, exc):
            raise flow from exc
        if away := unreachable(label, exc):
            raise CustomError(away, temporary=True) from exc
        found = leaf(exc)
        if isinstance(found, FileNotFoundError):  # a local one, started by its command
            msg = f"could not start {label}: this computer has no such program. Check the command"
            raise CustomError(msg) from exc
        words = f"{type(found).__name__}: {found}" if str(found) else type(found).__name__
        msg = f"could not connect to {label} ({words[:300]})"
        raise CustomError(redact(msg, [key] if key else [])) from exc


def _flow_failure(
    label: str, exc: BaseException | None, answered: ConnectorError | None = None
) -> CustomError | None:
    """What a sign-in said when it stopped, in plain words: the SDK's errors, or Enzo's own
    (a CustomError raised by the sign-in code), wherever the SDK's wrapping put them.
    ``answered``: the HTTP error it stopped on, if one."""
    if exc is None:
        return None
    found = leaf(exc)
    if isinstance(found, CustomError):
        return found
    if not isinstance(found, OAuthFlowError):
        return None
    if answered is not None and answered.temporary:
        return CustomError(
            f"The sign-in did not finish. {answered}", temporary=True, status=answered.status
        )
    if isinstance(found, OAuthRegistrationError):
        return CustomError("This server needs a client registered by hand; use a key for now")
    # The SDK's own words hold status codes, JSON and parser errors: they go to the log.
    log.warning("custom.sign_in_failed", extra={"error": type(found).__name__})
    return CustomError(
        f"{label} did not finish the sign-in. Try again; if it keeps failing, use a key for now"
    )


def short_name(tool: Tool[Any, Any], name: str) -> str:
    """A server's tool as the user sees it: without the ``<name>_`` in front."""
    return tool.name.removeprefix(f"{name}_")


def tool_infos(
    tools: Sequence[Tool[Any, Any]], name: str, off: Collection[str] = ()
) -> list[ToolInfo]:
    return [
        ToolInfo(
            name=short_name(t, name),
            title=t.description.split(": ", 1)[-1][:120],
            changes=t.requires_approval,
            on=short_name(t, name) not in off,
        )
        for t in tools
    ]
