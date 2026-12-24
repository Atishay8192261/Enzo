"""Write server/src/enzo/_release.json: the version, and the SHA-256 of every terminal-app build, as
packed for the release and as unpacked to run.

The package published to PyPI then pins exactly which binaries `enzo` may download and run.
Usage: python pin_tui.py <folder with enzo-tui-*.xz> <version>
"""

import hashlib
import json
import lzma
import sys
from pathlib import Path

TARGETS = ("darwin-arm64", "linux-x64", "linux-arm64")
folder, version = Path(sys.argv[1]), sys.argv[2]
tui = {}
for target in TARGETS:
    packed = folder / f"enzo-tui-{target}.xz"
    if not packed.is_file():
        sys.exit(f"missing {packed}: every platform must be built before the package is")
    binary = lzma.decompress(packed.read_bytes())
    tui[target] = {
        "name": packed.name,
        "sha256": hashlib.sha256(packed.read_bytes()).hexdigest(),
        "size": packed.stat().st_size,
        "binary_sha256": hashlib.sha256(binary).hexdigest(),
        "binary_size": len(binary),
    }
out = Path("server/src/enzo/_release.json")
out.write_text(json.dumps({"version": version, "tui": tui}, indent=2) + "\n", encoding="utf-8")
print(f"pinned {len(tui)} terminal-app builds for {version} in {out}")
