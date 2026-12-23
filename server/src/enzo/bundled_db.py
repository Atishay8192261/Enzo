"""The Postgres that ships with Enzo, so a user installs nothing else (#23, ADR 0016).

``pixeltable-pgserver`` carries Postgres 16 and pgvector as wheels for macOS and Linux. It listens
only on a Unix socket inside the data folder (no network port), and the folder is the user's alone.
It stops when the gateway that started it exits; a stale lock from a crash is cleaned on the next
start. Its pgvector library is swapped for Enzo's portable build before it starts
(``enzo.bundled_vector``): the wheel's own can crash Postgres on another processor.

Postgres here lets in anyone who reaches its socket (no password), so the socket must never sit
where another local user can reach it. pgserver moves it out of the data folder when that path is
too long for a socket, to its runtime folder, which is the shared temp folder when
``XDG_RUNTIME_DIR`` is unset; it keeps its start lock there too, one file for every user. Enzo
points both at a folder of the user's own (``runtime_dir``) before pgserver starts anything.

Run as root, pgserver runs Postgres as a ``pgserver`` user and opens every folder above the data
folder to all local users so that user can reach it: ``/root`` and Enzo's own data folder
included. So as root the database lives under ``/var/lib/enzo-db`` instead (``pgdata``), where
the folders above it hold nothing else; one made earlier in the data folder is moved there.
"""

import atexit
import hashlib
import json
import logging
import os
import shutil
import stat
import tempfile
import threading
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

#: Where root's databases go (one folder per data folder), see the module's docstring.
ROOT_DATABASES = Path("/var/lib/enzo-db")

log = logging.getLogger("enzo.database")

#: How often the gateway looks whether its database still runs.
WATCH_S = 2.0
#: The longest wait between two tries to start one that fails.
WATCH_MOST_S = 60.0
#: Failed tries before the apps say it needs the user.
TELL_AFTER = 3


def set_up(data: Path) -> bool:
    """The database exists already: a start takes seconds, not the first start's minute (#56)."""
    return (pgdata(data) / "PG_VERSION").is_file()


def pgdata(data: Path) -> Path:
    """The database's folder for Enzo's data folder ``data``: inside it, or for root (whose
    Postgres runs as another user) under ``ROOT_DATABASES``, named by the data folder's path."""
    inside = data / "postgres"
    if os.geteuid() != 0:
        return inside
    name = hashlib.sha256(str(data.expanduser().resolve()).encode()).hexdigest()[:12]
    return ROOT_DATABASES / name / "postgres"


def _move_old(data: Path, target: Path) -> None:
    """Move a database made in the data folder before ``pgdata`` changed, unless one is already
    at ``target`` or the old one may still be running (it is then moved on a later start)."""
    old = data / "postgres"
    if old == target or target.exists() or not (old / "PG_VERSION").is_file():
        return
    if _still_running(old):
        log.warning("database.not_moved", extra={"reason": "a server may still use it"})
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(old, target)
    log.info("database.moved", extra={"to": str(target)})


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
        from pixeltable_pgserver.postgres_server import (  # noqa: PLC0415 - heavy
            PostgresServer,
            get_server,
        )

    keep_private(PostgresServer, runtime_dir())
    private_dir(data)
    folder = pgdata(data)
    with PostgresServer._lock:
        _move_old(data, folder)
    folder.parent.mkdir(parents=True, exist_ok=True)
    server = get_server(
        folder,
        cleanup_mode="stop",
        postgres_version=bundled_vector.POSTGRES,  # the version Enzo's pgvector is built for
    )
    forget_dead_users(server)
    # Before any migration runs: whether this server's databases may create the extension.
    server.psql(vector.setting())
    exists = server.psql("SELECT 1 FROM pg_database WHERE datname = 'enzo';")
    if "(1 row)" not in exists:
        server.psql("CREATE DATABASE enzo;")
    _keep_memory_private(server)
    url: str = server.get_uri(database=DATABASE, driver="asyncpg")
    return url


class Watch:
    """Starts the bundled server again whenever it dies under a running gateway (killed, out of
    memory): until then every request fails. Its address stays the same, so the pool reconnects.
    A server that cannot start (a full disk) is tried less and less often, up to a minute apart."""

    def __init__(self, data: Path, *, every_s: float = WATCH_S) -> None:
        from pixeltable_pgserver.postgres_server import PostgresServer  # noqa: PLC0415 - heavy

        self._server = PostgresServer._instances[pgdata(data)]
        self._every = every_s
        self._ending = threading.Event()
        self._failures = 0
        self._down = False
        self._thread = threading.Thread(target=self._run, name="database-watch", daemon=True)
        self._thread.start()
        atexit.register(self.end)  # after the server's own hook, so it runs before it

    @property
    def problem(self) -> str | None:
        """What the apps say while the database is down; None while it runs."""
        if not self._down:
            return None
        if self._failures < TELL_AFTER:
            return "Enzo's database stopped and is starting again. Try again in a moment."
        return (
            "Enzo's database can't start. Check that the disk isn't full, then restart Enzo. "
            "`enzo logs` says why."
        )

    def end(self) -> None:
        self._ending.set()
        self._thread.join()

    def _run(self) -> None:
        wait = self._every
        while not self._ending.wait(wait):
            wait = self._every
            if self._runs():
                self._is_back()
                continue
            if not self._down:
                log.error("database.died")
                self._down = True
            try:
                with self._server._lock:
                    if not self._ending.is_set():
                        self._server.ensure_postgres_running()
                self._is_back()
            except Exception:
                self._failures += 1
                if self._failures == 1:  # the reason, once; Postgres's own log has every try
                    log.exception("database.start_failed")
                wait = min(self._every * 2**self._failures, WATCH_MOST_S)

    def _is_back(self) -> None:
        if self._down:
            log.info("database.back", extra={"failures": self._failures})
            self._down, self._failures = False, 0

    def _runs(self) -> bool:
        """Our own server, not another program that has its old number since."""
        from pixeltable_pgserver.utils import PostmasterInfo  # noqa: PLC0415 - heavy

        info = PostmasterInfo.read_from_pgdata(self._server.pgdata)
        return info is not None and info.is_running()


def _keep_memory_private(server: "PostgresServer") -> None:
    """Postgres shares memory between its processes through ``/dev/shm`` (or macOS's own list),
    which every program of this user can open, a command in its sandbox too. In its own folder
    instead: from its next start, which is now when no other Enzo uses it."""
    if "mmap" in server.psql("SHOW dynamic_shared_memory_type;"):
        return
    server.psql("ALTER SYSTEM SET dynamic_shared_memory_type = 'mmap';")
    if server.global_process_id_list._get() == [os.getpid()]:
        with server._lock:
            server._stop()
            server.ensure_postgres_running()


def runtime_dir() -> Path:
    """A short folder that only this user can open, for the socket and the start lock: the
    session's own runtime folder when the system gives one, else ``enzo-<uid>`` in the temp
    folder, checked to be this user's real folder (not a link or another user's) every time."""
    own = os.environ.get("XDG_RUNTIME_DIR")
    if own and _private(Path(own)):
        base = Path(own) / "enzo"
    else:
        base = Path(tempfile.gettempdir()) / f"enzo-{os.getuid()}"
    base.mkdir(mode=0o700, exist_ok=True)
    if not _private(base, exact=False):
        msg = (
            f"{base} is not a folder of this user's own, so Enzo will not put its database "
            "socket there; remove it or set XDG_RUNTIME_DIR to a private folder"
        )
        raise RuntimeError(msg)
    base.chmod(0o700)
    return base


def _private(path: Path, *, exact: bool = True) -> bool:
    """A real folder (not a link) of this user's, closed to others (``exact``) or closable."""
    try:
        info = path.lstat()
    except OSError:
        return False
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        return False
    return not exact or info.st_mode & 0o077 == 0


def keep_private(server_class: "type[PostgresServer]", folder: Path) -> None:
    """Point pgserver's runtime folder (socket fallback) and its start lock at ``folder``. The
    lock is pgserver's own kind (an inter-process file lock), so all of this user's Enzos still
    take turns starting it."""
    if server_class.runtime_path == folder:
        return
    lock = folder / ".lockfile"
    server_class.runtime_path = folder
    server_class.lock_path = lock
    server_class._lock = type(server_class._lock)(lock)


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


def _still_running(folder: Path) -> bool:
    """A Postgres may still run on ``folder``: its ``postmaster.pid`` names a live process."""
    try:
        first = (folder / "postmaster.pid").read_text(encoding="utf-8").split()[0]
    except (OSError, IndexError):
        return False
    return not first.isdigit() or _running(int(first))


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
