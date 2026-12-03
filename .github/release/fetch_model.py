"""Download the search-by-meaning model archive from its source and check it, for the release.

The GitHub release then carries the exact archive Enzo pins (ADR 0030, ADR 0048): the archive's
SHA-256 and size, and each file Enzo keeps from it, are checked here the way Enzo checks them
(``enzo.semantic.model.fetch`` runs on the downloaded bytes). Nothing else is attached.
Usage: uv run --project server python -I .github/release/fetch_model.py <out folder>
"""

import hashlib
import sys
import tempfile
from pathlib import Path

import httpx2

from enzo.semantic.model import MINILM, fetch, verify

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
target = out / MINILM.asset
digest = hashlib.sha256()
with (
    httpx2.Client(timeout=httpx2.Timeout(120.0, connect=15.0)) as http,
    http.stream("GET", MINILM.url, follow_redirects=True) as reply,
    target.open("wb") as file,
):
    reply.raise_for_status()
    for block in reply.iter_bytes():
        digest.update(block)
        file.write(block)
if digest.hexdigest() != MINILM.sha256 or target.stat().st_size != MINILM.size:
    target.unlink()
    sys.exit(f"{MINILM.url} is not the pinned archive (sha256 {digest.hexdigest()})")

# The same checks Enzo makes when it downloads the archive: every file it keeps, by hash.
body = target.read_bytes()
local = httpx2.Client(transport=httpx2.MockTransport(lambda _r: httpx2.Response(200, content=body)))
with tempfile.TemporaryDirectory() as models:
    fetch(Path(models), MINILM, local)
    verify(Path(models), MINILM)
print(f"{target.name}: {MINILM.size:,} bytes, sha256 {MINILM.sha256}, every pinned file checked")
