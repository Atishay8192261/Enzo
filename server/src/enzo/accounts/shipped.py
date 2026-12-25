"""The sign-in apps Enzo ships, for Google (ADR 0112) and GitHub (ADR 0113).

Google's is one the release build puts in the package.

The release workflow writes Enzo's own OAuth client into ``_release.json``
(``.github/release/pin_sign_in.py``); a copy built without it, or run from a clone, has none and
asks for the user's own client as before. The values are not secret: Google does not treat an
installed app's client secret as one, and anyone can read them out of the published package.

GitHub's app is in the source, and its client secret goes in the same way (ADR 0127). A copy
without it signs in with a typed code.
"""

import logging
import re
from dataclasses import replace

from pydantic import SecretStr, ValidationError

from enzo import tui
from enzo.accounts.github import GitHubApp
from enzo.accounts.google import GoogleClient

log = logging.getLogger("enzo.accounts.shipped")

#: Enzo's GitHub App: its public client ID and name; :func:`shipped_github` adds the secret. None
#: turns it off: then GitHub connects with a token, or the user's own OAuth App.
GITHUB_APP: GitHubApp | None = GitHubApp(
    client_id="Iv23liGZiBgqJJbhhawF", slug="enzo-personal-agent", name="Enzo Personal Agent"
)


def shipped_google() -> GoogleClient | None:
    found = (tui.release_meta() or {}).get("google_client")
    if found is None:
        return None
    try:
        return GoogleClient.model_validate(found)
    except ValidationError:  # never a reason not to start: the user's own client still works
        log.warning("shipped google client unreadable")
        return None


_GITHUB_SECRET = re.compile(r"[A-Za-z0-9_-]{16,128}")


def shipped_github(configured: SecretStr | None = None) -> GitHubApp | None:
    """Enzo's GitHub App with its client secret: the one from the environment (to try a copy that
    ships none), else the release's. Without a usable one, signing in takes a typed code."""
    if GITHUB_APP is None:
        return None
    found = configured.get_secret_value().strip() if configured else None
    if not found:
        found = (tui.release_meta() or {}).get("github_client_secret")
    if found is None:
        return GITHUB_APP
    if not isinstance(found, str) or not _GITHUB_SECRET.fullmatch(found):
        log.warning("github client secret unreadable")  # never a reason not to start
        return GITHUB_APP
    return replace(GITHUB_APP, client_secret=SecretStr(found))
