"""The installed Enzo's gateway on the bundled Postgres, checked for its pgvector (ADR 0016).

``offline``: the first start cannot fetch Enzo's portable pgvector. The gateway must still start;
the wheel's own library is gone, the server says ``enzo.pgvector = off``, the database has no
extension and no vectors, and /memory says search by meaning is off.
``online`` (after ``offline``): the next start puts the verified build in place; the same
database then gets the extension and its vectors, a cosine distance works, and the
local search model gets ready.

Run with the installed Enzo's Python, with ENZO_RELEASE_BASE and ENZO_VAULT_KEY set.
"""

import asyncio
import json
import os
import sys
import time
from decimal import Decimal

import httpx2
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from enzo import bundled_db, bundled_vector, launcher
from enzo.cli import log_file
from enzo.paths import data_dir, state_dir

PORT = int(os.environ.get("ENZO_PORT", "8787"))


async def database(url: str) -> dict[str, object]:
    engine = create_async_engine(url)
    try:
        async with engine.connect() as conn:
            found: dict[str, object] = {
                "setting": await conn.scalar(text("SELECT current_setting('enzo.pgvector', true)")),
                "extension": await conn.scalar(
                    text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
                ),
                "column": await conn.scalar(
                    text(
                        "SELECT count(*) FROM information_schema.columns "
                        "WHERE table_name = 'chunks' AND column_name = 'embedding'"
                    )
                ),
            }
            if found["extension"]:
                found["distance"] = await conn.scalar(
                    text("SELECT round(('[1,2,3]'::vector <=> '[3,2,1]'::vector)::numeric, 6)")
                )
            return found
    finally:
        await engine.dispose()


def memory_line() -> str:
    """What /memory says about search by meaning, once the index has looked at the database."""
    line = ""
    headers = launcher.auth_headers(state_dir(), PORT)  # the gateway asks for its token (ADR 0097)
    for _ in range(120):
        reply = httpx2.get(f"{launcher.url_for(PORT)}/memory", headers=headers, timeout=5)
        line = reply.raise_for_status().json()["search"] or ""
        if "getting ready" not in line:
            break
        time.sleep(0.5)
    return line


def events() -> list[dict[str, object]]:
    lines = log_file().read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.startswith("{")]


def main(mode: str) -> None:
    state = state_dir()
    gateway = launcher.attach(state, PORT)
    try:
        assert launcher.health(PORT)["version"] == os.environ["VERSION"], "wrong gateway"
        install = bundled_vector.bundled()
        status = bundled_vector.inspect(install)
        url = bundled_db.url_for_command(data_dir(), create=False)
        assert url is not None
        found = asyncio.run(database(url))
        line = memory_line()
        print(mode, status, found, line, sep="\n  ")
        logged = [e for e in events() if e.get("event") == "database.pgvector"]
        print("  logged:", logged[-1])
        if mode == "offline":
            assert status.state == "pending", status
            assert not install.library.exists(), "the wheel's own library is still there"
            assert found == {"setting": "off", "extension": None, "column": 0}, found
            assert "cannot compare meanings yet" in line, line
            assert logged[-1]["state"] == "unavailable", logged[-1]
        else:
            pinned = bundled_vector.pins()
            assert pinned is not None, "this package pins no pgvector builds"
            assert status.state == "portable", status
            assert found == {
                "setting": None,
                "extension": pinned.version,
                "column": 1,
                "distance": Decimal("0.285714"),
            }, found
            assert "finds memories, past chats and Library documents by meaning" in line, (
                line,
                [e for e in events() if str(e.get("event", "")).startswith("semantic.")],
            )
            assert logged[-1]["state"] == "portable", logged[-1]
            assert any(e.get("event") == "database.vectors_added" for e in events())
    finally:
        launcher.release(state)
    time.sleep(1)
    assert launcher.health(PORT) is None, "gateway still running after the last app closed"
    print(f"{mode} ok:", gateway.url)


if __name__ == "__main__":
    main(sys.argv[1])
