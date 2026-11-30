"""Add Enzo's portable pgvector builds to server/src/enzo/_release.json (run after pin_tui.py).

The package then pins exactly which library `enzo` may put into the bundled Postgres, and for
which pixeltable-pgserver (the exact one in server/uv.lock) it was built.
Usage: python pin_pgvector.py <folder with enzo-pgvector-*>
"""

import hashlib
import json
import re
import sys
import tomllib
from pathlib import Path

TARGETS = ("darwin-arm64", "darwin-x64", "linux-x64", "linux-arm64")
folder = Path(sys.argv[1])
out = Path("server/src/enzo/_release.json")
meta = json.loads(out.read_text(encoding="utf-8"))
lock = tomllib.loads(Path("server/uv.lock").read_text(encoding="utf-8"))
(pgserver,) = [p["version"] for p in lock["package"] if p["name"] == "pixeltable-pgserver"]

builds, versions = {}, set()
for target in TARGETS:
    suffix = "dylib" if target.startswith("darwin") else "so"
    found = sorted(folder.glob(f"enzo-pgvector-*-{target}.*"))
    if len(found) != 1:
        sys.exit(f"expected one pgvector build for {target} in {folder}, found {found}")
    library = found[0]
    named = re.fullmatch(rf"enzo-pgvector-(\d+\.\d+\.\d+)-{target}\.{suffix}", library.name)
    if named is None:
        sys.exit(f"unexpected pgvector build name: {library.name}")
    versions.add(named[1])
    builds[target] = {
        "name": library.name,
        "sha256": hashlib.sha256(library.read_bytes()).hexdigest(),
        "size": library.stat().st_size,
    }
if len(versions) != 1:
    sys.exit(f"the builds are of different pgvector versions: {sorted(versions)}")
meta["pgvector"] = {"version": versions.pop(), "pgserver": pgserver, "builds": builds}
out.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
print(f"pinned {len(builds)} pgvector builds for pixeltable-pgserver {pgserver} in {out}")
