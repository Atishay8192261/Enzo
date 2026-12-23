"""The sign-in apps Enzo ships, for Google (ADR 0112) and GitHub (ADR 0113).

Google's is one the release build puts in the package.

The release workflow writes Enzo's own OAuth client into ``_release.json``
(``.github/release/pin_sign_in.py``); a copy built without it, or run from a clone, has none and
asks for the user's own client as before. The values are not secret: Google does not treat an
installed app's client secret as one, and anyone can read them out of the published package.
"""

import logging

from pydantic import ValidationError

from enzo import tui
from enzo.accounts.github import GitHubApp
from enzo.accounts.google import GoogleClient

log = logging.getLogger("enzo.accounts.shipped")

#: Enzo's GitHub App: a public client ID and name, no secret (the device flow needs none). None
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
