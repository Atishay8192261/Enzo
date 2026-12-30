"""Check the client secret of Enzo's GitHub App with GitHub, then add it to
server/src/enzo/_release.json (ADR 0127; run after pin_tui.py, on a release's tag only).

Reads ENZO_GITHUB_CLIENT_SECRET from the environment (the `release` environment's secrets). Missing,
malformed or refused by GitHub, it stops the release: a package whose GitHub sign-in fell back to a
typed code must never go out unnoticed. It never prints the value, nor what GitHub wrote beyond its
error code.

The check asks GitHub to exchange a code nobody was given, so it can never sign anyone in. GitHub's
documents name the two answers: `incorrect_client_credentials` for a wrong secret and
`bad_verification_code` when only the code is wrong. That proves the secret only if GitHub looks at
it before the code, so a made-up secret goes first and must be refused.
Usage: python pin_github_secret.py [--check]   (--check: ask GitHub only, and write nothing)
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

#: The app's public client ID, as in enzo.accounts.shipped (a test compares them).
CLIENT_ID = "Iv23liGZiBgqJJbhhawF"
NAME = "ENZO_GITHUB_CLIENT_SECRET"
SECRET = re.compile(r"[A-Za-z0-9_-]{16,128}")
ERROR = re.compile(r"[a-z_]{1,40}")

TOKEN_URL = "https://github.com/login/oauth/access_token"
FAKE_CODE = "made-up-by-enzos-release-check"
MADE_UP_SECRET = "made-up-by-enzos-release"

RIGHT = (200, "bad_verification_code")
WRONG = (200, "incorrect_client_credentials")


def ask(secret: str) -> tuple[int, str]:
    """GitHub's HTTP status and error code for this secret and the made-up code."""
    form = {"client_id": CLIENT_ID, "client_secret": secret, "code": FAKE_CODE}
    request = urllib.request.Request(
        TOKEN_URL, urllib.parse.urlencode(form).encode(), {"Accept": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            status, raw = response.status, response.read()
    except urllib.error.HTTPError as refused:
        status, raw = refused.code, b""
    except (OSError, http.client.HTTPException) as exc:
        sys.exit(
            f"could not ask GitHub about the sign-in ({type(exc).__name__}): run this job again"
        )
    try:
        body = json.loads(raw)
    except ValueError:
        return status, "unreadable"
    error = body.get("error") if isinstance(body, dict) else None
    return status, error if isinstance(error, str) and ERROR.fullmatch(error) else "unreadable"


def check(secret: str) -> None:
    """Stop unless GitHub accepts this secret."""
    answer = ask(MADE_UP_SECRET)
    if answer != WRONG:
        sys.exit(
            f"GitHub answered {answer[0]} {answer[1]} to a made-up secret, not {WRONG[0]} "
            f"{WRONG[1]}: this check can't tell whether the real one is right"
        )
    answer = ask(secret)
    if answer != RIGHT:
        sys.exit(
            f"GitHub does not accept Enzo's client secret: it answered {answer[0]} {answer[1]}, "
            f"not {RIGHT[0]} {RIGHT[1]}. Check {NAME} in the `release` environment"
        )


def main(args: Sequence[str] = ()) -> None:
    if list(args) not in ([], ["--check"]):
        sys.exit("usage: python pin_github_secret.py [--check]")
    secret = os.environ.get(NAME, "").strip()
    if not secret:
        sys.exit(f"{NAME} is not set in the `release` environment (ADR 0127)")
    if not SECRET.fullmatch(secret):
        sys.exit(f"{NAME} is not a GitHub client secret")
    check(secret)
    if args:
        print("GitHub accepts Enzo's client secret: nothing was built or written")
        return
    out = Path("server/src/enzo/_release.json")
    meta = json.loads(out.read_text(encoding="utf-8"))
    meta["github_client_secret"] = secret
    out.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    print(f"GitHub accepts Enzo's client secret: added to {out}")


if __name__ == "__main__":
    main(sys.argv[1:])
