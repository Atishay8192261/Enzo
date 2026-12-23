"""The sign-in app Enzo ships for Google (ADR 0112): one the release build puts in the package.

The release workflow writes Enzo's own OAuth client into ``_release.json``
(``.github/release/pin_sign_in.py``); a copy built without it, or run from a clone, has none and
asks for the user's own client as before. The values are not secret: Google does not treat an
installed app's client secret as one, and anyone can read them out of the published package.
"""

import logging

from pydantic import ValidationError

from enzo import tui
from enzo.accounts.google import GoogleClient

log = logging.getLogger("enzo.accounts.shipped")


def shipped_google() -> GoogleClient | None:
    found = (tui.release_meta() or {}).get("google_client")
    if found is None:
        return None
    try:
        return GoogleClient.model_validate(found)
    except ValidationError:  # never a reason not to start: the user's own client still works
        log.warning("shipped google client unreadable")
        return None
