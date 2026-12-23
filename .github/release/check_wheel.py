"""Check that the built wheel carries what Enzo needs to run.

A failure names the fields only, never what they hold: the release info carries Enzo's Google
sign-in (ADR 0112), and a build log is no place for it.
Usage: python check_wheel.py dist/python/enzo_agent-<version>-py3-none-any.whl
"""

import json
import sys
import zipfile
from pathlib import Path

NEEDED = (
    "enzo/_release.json",
    "enzo/webapp/index.html",
    "enzo/migrations/env.py",
    "enzo/brain/brains.toml",
)
TARGETS = ["darwin-arm64", "linux-arm64", "linux-x64"]

#: Enzo's own package: 3.5 MB on 2026-12-22. More needs a reason in the pull request.
MOST_BYTES = 4_000_000

if (size := Path(sys.argv[1]).stat().st_size) > MOST_BYTES:
    sys.exit(f"the wheel is {size / 1e6:.1f} MB, over its limit of {MOST_BYTES / 1e6:.1f} MB")
with zipfile.ZipFile(sys.argv[1]) as wheel:
    names = wheel.namelist()
    for needed in NEEDED:
        if needed not in names:
            sys.exit(f"{needed} missing from the wheel")
    meta = json.loads(wheel.read("enzo/_release.json"))
builds = {"tui": meta.get("tui", {}), "pgvector": meta.get("pgvector", {}).get("builds", {})}
for name, found in builds.items():
    if sorted(found) != TARGETS:
        sys.exit(f"{name} has builds for {sorted(found)}, not {TARGETS}; fields: {sorted(meta)}")
print("wheel ok:", len(names), "files")
