"""A model stand-in for self-host tests: scripts/footprint.py's, on any address. Writes the
brains file that points Enzo at it, then serves until killed."""

import sys
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import footprint as fp  # noqa: E402

host, port, url, brains = sys.argv[1], int(sys.argv[2]), sys.argv[3], Path(sys.argv[4])
brains.write_text(fp.brains_toml(url))
print(f"stand-in on {host}:{port}, Enzo reaches it at {url}", flush=True)
ThreadingHTTPServer((host, port), fp._StandIn).serve_forever()
