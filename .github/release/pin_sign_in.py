"""Add Enzo's own Google sign-in to server/src/enzo/_release.json (run after pin_tui.py).

Reads ENZO_GOOGLE_CLIENT_ID and ENZO_GOOGLE_CLIENT_SECRET from the environment (the `release`
environment's secrets). Without them the package is built without the one-click sign-in: Enzo then
asks for the user's own Google client, as it does from a clone. One without the other, or a value
that is not a Desktop app client's, stops the release. It never prints a value.
Usage: python pin_sign_in.py
"""

import json
import os
import re
import sys
from pathlib import Path

ID = re.compile(r"[0-9A-Za-z._-]+\.apps\.googleusercontent\.com")
SECRET = re.compile(r"[A-Za-z0-9_-]{16,128}")

out = Path("server/src/enzo/_release.json")
client_id = os.environ.get("ENZO_GOOGLE_CLIENT_ID", "").strip()
secret = os.environ.get("ENZO_GOOGLE_CLIENT_SECRET", "").strip()
if not client_id and not secret:
    print("::warning::no Google client: this build asks users for their own (ADR 0112)")
    sys.exit(0)
if not client_id or not secret:
    sys.exit("only one of the Google client's ID and secret is set: set both, or neither")
if not ID.fullmatch(client_id):
    sys.exit("ENZO_GOOGLE_CLIENT_ID is not a Google client ID (…apps.googleusercontent.com)")
if not SECRET.fullmatch(secret):
    sys.exit("ENZO_GOOGLE_CLIENT_SECRET is not a Google client secret")
meta = json.loads(out.read_text(encoding="utf-8"))
meta["google_client"] = {"client_id": client_id, "client_secret": secret}
out.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
print(f"added Enzo's Google sign-in to {out}")
