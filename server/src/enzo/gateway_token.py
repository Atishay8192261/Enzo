"""The gateway's token on an installed Enzo (ADR 0097).

The first gateway start makes one random token and keeps it in the state folder, readable only by
the user. ``ENZO_API_TOKEN`` still wins when it is set. Enzo's own programs read it from the same
place; commands Enzo runs never get it (``tools/shell.py`` passes an allowlist).
"""

import secrets
from pathlib import Path

from pydantic import SecretStr

from enzo.accounts.vault import write_private
from enzo.config import Settings

FILE = "gateway-token"


def local_token(state: Path) -> str:
    """This installation's token: the file's, made on the first call."""
    path = state / FILE
    if path.is_file() and (token := path.read_text(encoding="utf-8").strip()):
        return token
    token = secrets.token_urlsafe(32)
    write_private(path, token + "\n")
    return token


def serving_token(state: Path) -> SecretStr:
    """The token a gateway started by the apps requires: the configured one, else the file's."""
    return Settings().api_token or SecretStr(local_token(state))


def known_token(state: Path) -> str | None:
    """The token to send to this computer's gateway, or None if it has none. Never makes one:
    only the gateway does, so a client cannot invent a token the gateway does not know."""
    if configured := Settings().api_token:
        return configured.get_secret_value()
    path = state / FILE
    return path.read_text(encoding="utf-8").strip() or None if path.is_file() else None
