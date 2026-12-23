"""Check that the built wheel carries what Enzo needs to run.

A failure names the fields only, never what they hold: the release info carries Enzo's Google
sign-in (ADR 0112), and a build log is no place for it.
Usage: python check_wheel.py dist/python/enzo_agent-<version>-py3-none-any.whl
"""

import json
import sys
import zipfile

NEEDED = (
    "enzo/_release.json",
    "enzo/webapp/index.html",
    "enzo/migrations/env.py",
    "enzo/brain/brains.toml",
)
TARGETS = ["darwin-arm64", "darwin-x64", "linux-arm64", "linux-x64"]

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
