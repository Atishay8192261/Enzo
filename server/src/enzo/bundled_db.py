"""The Postgres that ships with Enzo, so a user installs nothing else (#23, ADR 0016).

``pixeltable-pgserver`` carries Postgres 16 and pgvector as wheels for macOS and Linux. It listens
only on a Unix socket inside the data folder (no network port), and the folder is the user's alone.
It stops when the gateway that started it exits; a stale lock from a crash is cleaned on the next
start. Its pgvector library is swapped for Enzo's portable build before it starts
(``enzo.bundled_vector``): the wheel's own can crash Postgres on another processor.
"""

import json
import logging
import os
import warnings
from pathlib import Path
from typing import TYPE_CHECKING

import httpx2
import psutil

from enzo import bundled_vector
from enzo.paths import private_dir

if TYPE_CHECKING:
    from pixeltable_pgserver.postgres_server import PostgresServer

DATABASE = "enzo"

log = logging.getLogger("enzo.database")


def set_up(data: Path) -> bool:
    """The database exists already: a start takes seconds, not the first start's minute (#56)."""
    return (data / "postgres" / "PG_VERSION").is_file()


def url_for_command(data: Path, *, create: bool) -> str | None:
    """Enzo's database for a command beside the gateway (`enzo trace`, `enzo eval`): the one
    ``ENZO_DATABASE_URL`` names, else the bundled one, which several processes share. None when
    there is none yet and ``create`` is off."""
    if url := os.environ.get("ENZO_DATABASE_URL"):
        return url
    if not create and not set_up(data):
        return None
    return start(data)


def start(data: Path, *, http: httpx2.Client | None = None) -> str:
    """Start (or reuse) the bundled server and return the ``asyncpg`` URL of Enzo's database."""
    vector = _pgvector(data, http)
    with warnings.catch_warnings():
        # platformdirs warns when XDG_RUNTIME_DIR is unset (it then uses a temp dir): harmless.
        warnings.simplefilter("ignore")
        from pixeltable_pgserver.postgres_server import get_server  # noqa: PLC0415 - heavy

    server = get_server(
        private_dir(data) / "postgres",
        cleanup_mode="stop",
        postgres_version=bundled_vector.POSTGRES,  # the version Enzo's pgvector is built for
    )
    forget_dead_users(server)
    # Before any migration runs: whether this server's databases may create the extension.
    server.psql(vector.setting())
    exists = server.psql("SELECT 1 FROM pg_database WHERE datname = 'enzo';")
    if "(1 row)" not in exists:
        server.psql("CREATE DATABASE enzo;")
    url: str = server.get_uri(database=DATABASE, driver="asyncpg")
    return url


def forget_dead_users(server: "PostgresServer") -> None:
    """pgserver stops Postgres when the last process using it exits, by the pids it keeps in
    ``.handle_pids.json``. A gateway that was killed or crashed never takes its pid out, and
    Postgres would then run on after every later Enzo closed: drop the pids that are gone."""
    pids: Path = server.global_process_id_list.path
    with server._lock:
        try:
            listed = json.loads(pids.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        alive = [p for p in listed if isinstance(p, int) and _running(p)]
        if alive != listed:
            pids.write_text(json.dumps(alive), encoding="utf-8")
            log.info("database.forgot_dead", extra={"pids": len(listed) - len(alive)})


def _running(pid: int) -> bool:
    try:
        return psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return False


def _pgvector(data: Path, http: httpx2.Client | None) -> bundled_vector.Status:
    """Enzo's portable pgvector in place, or search by meaning off for this start (logged)."""
    if http is None:
        with httpx2.Client(timeout=httpx2.Timeout(30.0, connect=10.0)) as own:
            status = bundled_vector.ensure(data, own)
    else:
        status = bundled_vector.ensure(data, http)
    if status.usable:
        log.info("database.pgvector", extra={"state": status.state})
    else:
        log.warning("database.pgvector", extra={"state": status.state, "reason": status.detail})
    return status
