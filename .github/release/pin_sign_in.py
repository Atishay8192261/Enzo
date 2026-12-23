"""Check Enzo's own Google sign-in with Google, then add it to server/src/enzo/_release.json
(run after pin_tui.py, on a release's tag only).

Reads ENZO_GOOGLE_CLIENT_ID and ENZO_GOOGLE_CLIENT_SECRET from the environment (the `release`
environment's secrets). Anything missing, malformed or refused by Google stops the release: a
package without a working one-click sign-in must never go out unnoticed. It never prints a value,
nor what Google wrote beyond its error code.

The check asks Google to exchange a code nobody was given, so it can never sign anyone in. Google
says `invalid_client` for a client it does not accept (seen 2026-12-23 with a made-up one) and
`invalid_grant` when only the code is wrong. That proves the secret only if Google looks at it
before the code, so a made-up secret goes first and must be refused.
Usage: python pin_sign_in.py [--check]   (--check: ask Google only, on a v0.0.0-signin-check tag)
"""

import http.client
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Sequence
from pathlib import Path

ID = re.compile(r"[0-9A-Za-z._-]+\.apps\.googleusercontent\.com")
SECRET = re.compile(r"[A-Za-z0-9_-]{16,128}")
ERROR = re.compile(r"[a-z_]{1,40}")

TOKEN_URL = "https://oauth2.googleapis.com/token"
FAKE_CODE = "made-up-by-enzos-release-check"
MADE_UP_SECRET = "GOCSPX-made-up-by-enzos-release"

RIGHT = (400, "invalid_grant")
WRONG = (401, "invalid_client")


def ask(client_id: str, secret: str) -> tuple[int, str]:
    """Google's HTTP status and error code for this client and the made-up code."""
    form = {
        "grant_type": "authorization_code",
        "code": FAKE_CODE,
        "client_id": client_id,
        "client_secret": secret,
        "redirect_uri": "http://127.0.0.1",
    }
    data = urllib.parse.urlencode(form).encode()
    try:
        with urllib.request.urlopen(TOKEN_URL, data, timeout=30) as response:
            return response.status, "no error"
    except urllib.error.HTTPError as refused:
        status = refused.code
        try:
            body = json.loads(refused.read())
        except (OSError, ValueError, http.client.HTTPException):
            return status, "unreadable"
    except (OSError, http.client.HTTPException) as exc:
        sys.exit(f"could not ask Google about the sign-in ({type(exc).__name__}): run this job again")
    error = body.get("error") if isinstance(body, dict) else None
    return status, error if isinstance(error, str) and ERROR.fullmatch(error) else "unreadable"


def check(client_id: str, secret: str) -> None:
    """Stop unless Google accepts this pair."""
    status, error = ask(client_id, MADE_UP_SECRET)
    if (status, error) != WRONG:
        sys.exit(
            f"Google answered {status} {error} to a made-up secret, not {WRONG[0]} {WRONG[1]}: "
            "this check can't tell whether the real one is right"
        )
    status, error = ask(client_id, secret)
    if (status, error) != RIGHT:
        sys.exit(
            f"Google does not accept Enzo's sign-in: it answered {status} {error}, not "
            f"{RIGHT[0]} {RIGHT[1]}. Check both values in the `release` environment"
        )


def main(args: Sequence[str] = ()) -> None:
    """``--check``: ask Google only, and write nothing."""
    if list(args) not in ([], ["--check"]):
        sys.exit("usage: python pin_sign_in.py [--check]")
    names = ("ENZO_GOOGLE_CLIENT_ID", "ENZO_GOOGLE_CLIENT_SECRET")
    client_id, secret = (os.environ.get(name, "").strip() for name in names)
    missing = [name for name, value in zip(names, (client_id, secret), strict=True) if not value]
    if missing:
        sys.exit(f"{' and '.join(missing)} not set in the `release` environment (ADR 0112)")
    if not ID.fullmatch(client_id):
        sys.exit("ENZO_GOOGLE_CLIENT_ID is not a Google client ID (…apps.googleusercontent.com)")
    if not SECRET.fullmatch(secret):
        sys.exit("ENZO_GOOGLE_CLIENT_SECRET is not a Google client secret")
    check(client_id, secret)
    if args:
        print("Google accepts Enzo's sign-in: nothing was built or written")
        return
    out = Path("server/src/enzo/_release.json")
    meta = json.loads(out.read_text(encoding="utf-8"))
    meta["google_client"] = {"client_id": client_id, "client_secret": secret}
    out.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    print(f"Google accepts Enzo's sign-in: added to {out}")


if __name__ == "__main__":
    main(sys.argv[1:])
