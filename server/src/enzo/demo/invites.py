"""Who is invited to the hosted demo, and the folders of each visitor's own Enzo (ADR 0103).

Everything lives under one folder (``~/.local/share/enzo/demo`` on the demo machine):
``invites.json`` (owner-only: each invite's link token) and ``visitors/<name>/`` with that
visitor's data, state, settings and workspace. Only the front door (:mod:`enzo.demo.door`)
starts, stops and deletes visitors' Enzos; ``enzo demo revoke`` only removes the invite.
"""

import json
import re
import secrets
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from enzo import gateway_token
from enzo.accounts.vault import create_key_file, write_private
from enzo.gateway.firstrun import mark_finished
from enzo.paths import private_dir

INVITES = "invites.json"
VISITORS = "visitors"
#: Each visitor's Enzo listens on 127.0.0.1 from here up; only the front door is public.
FIRST_PORT = 8801
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
#: What a link token looks like (``secrets.token_urlsafe(24)``); anything else matches no invite.
TOKEN = re.compile(r"[A-Za-z0-9_-]{32}")
#: A visitor's helpers: fewer at once and fewer tokens each than on a user's own Enzo, so one
#: visitor cannot spend the demo's model budget for everyone.
HELPERS_MAX = "2"
#: How long an invite link works. After that the link and its cookie open nothing and the
#: visitor's Enzo stops; their folders stay until ``enzo demo revoke`` (``renew`` reopens it).
DAYS = 14
HELPER_TOKENS = "200000"
#: Kept from the demo machine's environment for every visitor's Enzo: the model keys and what
#: a process needs to run. Nothing else (no ENZO_* setting, no token) reaches a visitor's Enzo.
PASSED_ON = (
    "PATH",
    "LANG",
    "LC_ALL",
    "TZ",
    "SSL_CERT_FILE",
    "HTTPS_PROXY",
    "HTTP_PROXY",
    "NO_PROXY",
    "ANTHROPIC_API_KEY",
    "OPENAI_API_KEY",
)


class InviteError(Exception):
    """An invite that cannot be made, in plain words."""


@dataclass(frozen=True)
class Invite:
    name: str
    token: str
    port: int
    created: str
    expires: str = ""

    def expired(self, now: datetime | None = None) -> bool:
        """The link no longer works. An invite with no end date (or a broken one) is expired:
        a link that works for ever is the mistake to avoid."""
        try:
            ends = datetime.fromisoformat(self.expires)
        except ValueError:
            return True
        return (now or datetime.now(UTC)) >= ends


def _ends(start: datetime) -> str:
    return (start + timedelta(days=DAYS)).isoformat()


def load(root: Path) -> dict[str, Invite]:
    """The invites, by name (none when the file is missing). An invite made before invites
    had an end date ends ``DAYS`` after it was made."""
    try:
        raw = json.loads((root / INVITES).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    found = {}
    for record in raw:
        if not record.get("expires"):
            try:
                record["expires"] = _ends(datetime.fromisoformat(record["created"]))
            except ValueError:
                record["expires"] = ""
        found[record["name"]] = Invite(**record)
    return found


def exists(root: Path) -> bool:
    """The invites file is there (an empty list included). Without it the front door deletes
    nothing: a missing file is a mistake, not "every invite was taken away"."""
    return (root / INVITES).is_file()


def find(root: Path, token: str | None) -> Invite | None:
    """The invite whose link carries ``token``, while it has not expired."""
    if not token or not TOKEN.fullmatch(token):
        return None
    given = token.encode()
    found = next(
        (i for i in load(root).values() if secrets.compare_digest(i.token.encode(), given)), None
    )
    return None if found is None or found.expired() else found


def _save(root: Path, invites: dict[str, Invite]) -> None:
    text = json.dumps([asdict(i) for i in invites.values()], indent=2) + "\n"
    write_private(private_dir(root) / INVITES, text)


def folder(root: Path, name: str) -> Path:
    return root / VISITORS / name


def create(root: Path, name: str) -> Invite:
    """A new invite and its visitor's folders: setup already done (the demo's key is the model
    account), a vault key of its own, and the gateway token the front door sends."""
    if not NAME.fullmatch(name):
        msg = f"{name!r} can't be an invite name: use lowercase letters, digits and dashes"
        raise InviteError(msg)
    invites = load(root)
    if name in invites:
        msg = f"{name} is invited already (enzo demo list shows the link)"
        raise InviteError(msg)
    home = folder(root, name)
    if home.exists():
        # A visitor of that name was taken away and their folders are not deleted yet: a new
        # invite must never open the old visitor's chats, memory or token.
        msg = (
            f"{name}'s old folders are still being deleted (the running demo does it within a "
            "minute). Try again then, or pick another name"
        )
        raise InviteError(msg)
    used = {i.port for i in invites.values()}
    port = next(p for p in range(FIRST_PORT, FIRST_PORT + 1000) if p not in used)
    now = datetime.now(UTC)
    invite = Invite(name, secrets.token_urlsafe(24), port, now.isoformat(), _ends(now))
    # The record first: the front door deletes visitor folders that have no invite.
    _save(root, {**invites, name: invite})
    config = private_dir(home / "config")
    create_key_file(config)
    mark_finished(config)
    gateway_token.local_token(private_dir(home / "state"))
    # One copy of the search model for every visitor (83 MB), not one each.
    (private_dir(home / "data") / "models").symlink_to(private_dir(root / "models"))
    private_dir(home / "workspace")
    return invite


def remove(root: Path, name: str) -> None:
    """Take the invite away; the front door then stops its Enzo and deletes its folders."""
    invites = load(root)
    if invites.pop(name, None) is None:
        msg = f"No invite called {name}"
        raise InviteError(msg)
    _save(root, invites)


def renew(root: Path, name: str) -> Invite:
    """Make the invite's link work for another ``DAYS`` days from now (same link)."""
    invites = load(root)
    if (invite := invites.get(name)) is None:
        msg = f"No invite called {name}"
        raise InviteError(msg)
    renewed = replace(invite, expires=_ends(datetime.now(UTC)))
    _save(root, {**invites, name: renewed})
    return renewed


def token_of(root: Path, name: str) -> str:
    """The gateway token of the visitor's Enzo, which the front door sends for them."""
    return (folder(root, name) / "state" / gateway_token.FILE).read_text(encoding="utf-8").strip()


def environment(root: Path, invite: Invite, here: dict[str, str]) -> dict[str, str]:
    """The environment of a visitor's Enzo: its own folders and port, the demo's limits, and
    the demo machine's model key from ``here``."""
    home = folder(root, invite.name)
    kept = {k: here[k] for k in PASSED_ON if k in here}
    return {
        **kept,
        "HOME": str(home),
        "ENZO_DATA_DIR": str(home / "data"),
        "ENZO_STATE_DIR": str(home / "state"),
        "ENZO_CONFIG_DIR": str(home / "config"),
        "ENZO_WORKSPACE_DIR": str(home / "workspace"),
        "ENZO_HOST": "127.0.0.1",
        "ENZO_PORT": str(invite.port),
        "ENZO_DEMO": "1",
        "ENZO_USE_ENV_KEYS": "1",
        "ENZO_NOTIFY": "0",
        "ENZO_DESKTOP": "0",
        "ENZO_HELPERS_MAX": HELPERS_MAX,
        "ENZO_HELPER_TOKENS": HELPER_TOKENS,
    }
