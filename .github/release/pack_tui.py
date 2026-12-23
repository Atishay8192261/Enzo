"""Pack a terminal-app binary for the release: <binary>.xz next to it.

`enzo` unpacks it with Python's own lzma (enzo.tui). Usage: python pack_tui.py <binary>
"""

import lzma
import sys
from pathlib import Path

#: The packed app, in MB: 28.3 on a Mac, 41.5 on Linux on 2026-12-23. More needs a reason in the
#: pull request.
MOST_MB = {"darwin": 31, "linux": 45}

binary = Path(sys.argv[1])
whole = binary.read_bytes()
packed = lzma.compress(whole, preset=9)
if lzma.decompress(packed) != whole:
    sys.exit(f"{binary} did not come back the same after packing")
out = binary.with_name(f"{binary.name}.xz")
out.write_bytes(packed)
print(f"{out}: {len(whole) / 1e6:.1f} MB packed to {len(packed) / 1e6:.1f} MB")
most = next(mb for system, mb in MOST_MB.items() if system in binary.name)
if len(packed) / 1e6 > most:
    sys.exit(f"{out.name} is over its limit of {most} MB. See .github/release/pack_tui.py.")
