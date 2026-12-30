"""The bundled Postgres stops when the last Enzo using it exits, even after a gateway was
killed or crashed earlier (its pid stays in pgserver's list otherwise)."""

import contextlib
import itertools
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import time
import warnings
from pathlib import Path

import psutil
import pytest

from enzo import bundled_db

# One process using the bundled server: `forget` drops dead users first, `crash` ends without
# exit hooks (as SIGKILL or a power cut does), otherwise it exits normally.
USER = """
import os, sys
from pathlib import Path
from pixeltable_pgserver.postgres_server import get_server
from enzo import bundled_db
server = get_server(Path(sys.argv[1]), cleanup_mode="stop")
if sys.argv[2] == "forget":
    bundled_db.forget_dead_users(server)
if sys.argv[2] == "crash":
    os._exit(0)
"""


def use(pgdata: Path, how: str) -> None:
    done = subprocess.run(  # noqa: S603 - this test's own script
        [sys.executable, "-c", USER, str(pgdata), how],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stderr


def postgres_running(pgdata: Path) -> bool:
    pid_file = pgdata / "postmaster.pid"
    if not pid_file.exists():
        return False
    pid = int(pid_file.read_text().split()[0])
    try:
        return psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return False


def stopped(pgdata: Path, within_s: float = 20) -> bool:
    deadline = time.monotonic() + within_s
    while time.monotonic() < deadline:
        if not postgres_running(pgdata):
            return True
        time.sleep(0.2)
    return False


def test_postgres_stops_after_a_crashed_user_once_the_last_one_exits(tmp_path: Path) -> None:
    pgdata = tmp_path / "postgres"
    try:
        use(pgdata, "crash")
        assert postgres_running(pgdata)
        listed = json.loads((pgdata / ".handle_pids.json").read_text())
        assert len(listed) == 1  # the crashed process is still counted as a user
        use(pgdata, "forget")
        assert stopped(pgdata), "Postgres runs on after the last Enzo exited"
        assert json.loads((pgdata / ".handle_pids.json").read_text()) == []
    finally:
        if postgres_running(pgdata):
            os.kill(int((pgdata / "postmaster.pid").read_text().split()[0]), 15)


# A gateway's database is killed under it, three times: the same address must answer again each
# time, also when another program has the dead server's number, and a normal exit stops it.
DIES = """
import asyncio, os, signal, subprocess, sys, time
from pathlib import Path
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from enzo import bundled_db

data = Path(sys.argv[1])
url = bundled_db.start(data)
pid_file = bundled_db.pgdata(data) / "postmaster.pid"
watch = bundled_db.Watch(data, every_s=0.2)

async def answers(engine):
    until = time.monotonic() + 20
    while time.monotonic() < until:
        try:
            async with engine.connect() as c:
                await c.execute(text("SELECT 1"))
            return True
        except Exception:
            await asyncio.sleep(0.1)
    return False

async def main():
    engine = create_async_engine(url, pool_pre_ping=True)
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    for turn in range(3):
        assert await answers(engine)
        while watch.problem:  # it answers a moment before its start is over
            await asyncio.sleep(0.02)
        dead = pid_file.read_text().split()[0]
        stale = pid_file.read_text().replace(dead, str(other.pid), 1)
        os.kill(int(dead), signal.SIGKILL)
        if turn == 1:  # its number belongs to someone else now
            pid_file.write_text(stale)
        old = ([dead], [str(other.pid)])
        while watch.problem is None and pid_file.exists():
            if pid_file.read_text().split()[:1] not in old:
                break
            await asyncio.sleep(0.02)
    print("answers again" if await answers(engine) else "still down")
    other.kill()
    other.wait()
    await engine.dispose()

asyncio.run(main())
"""


@pytest.mark.timeout(120)  # three restarts: a slow machine needs more than 30 s
def test_a_database_that_dies_under_the_gateway_comes_back(tmp_path: Path) -> None:
    done = subprocess.run(  # noqa: S603 - this test's own script
        [sys.executable, "-c", DIES, str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    assert (done.returncode, done.stdout) == (0, "answers again\n"), done.stderr
    assert stopped(bundled_db.pgdata(tmp_path)), "the watch kept Postgres on after a normal exit"


class _Broken:
    """A server that cannot start, e.g. on a full disk."""

    def __init__(self, folder: Path) -> None:
        self.pgdata = folder
        self._lock = contextlib.nullcontext()
        self.tries: list[float] = []
        self.fixed = False

    def ensure_postgres_running(self) -> None:
        self.tries.append(time.monotonic())
        if not self.fixed:
            raise OSError(28, "No space left on device")


def test_a_database_that_cannot_start_is_tried_less_often_and_the_apps_say_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # platformdirs, when XDG_RUNTIME_DIR is unset
        from pixeltable_pgserver.postgres_server import PostgresServer  # noqa: PLC0415 - heavy

    server = _Broken(bundled_db.pgdata(tmp_path))
    monkeypatch.setitem(PostgresServer._instances, server.pgdata, server)
    monkeypatch.setattr(bundled_db.Watch, "_runs", lambda _self: server.fixed)
    with caplog.at_level(logging.INFO, logger="enzo.database"):
        watch = bundled_db.Watch(tmp_path, every_s=0.02)
        try:
            words = set()
            until = time.monotonic() + 10
            while len(server.tries) < 5 and time.monotonic() < until:
                words.add(watch.problem)
                time.sleep(0.005)
            waits = [b - a for a, b in itertools.pairwise(server.tries)]
            assert all(w >= 0.02 * 2 ** (n + 1) for n, w in enumerate(waits)), waits
            assert any("starting again" in (w or "") for w in words)
            assert "can't start" in (watch.problem or "")
            server.fixed = True
            while watch.problem is not None and time.monotonic() < until:
                time.sleep(0.01)
            assert watch.problem is None
        finally:
            watch.end()
    said = [r.message for r in caplog.records]
    assert said == ["database.died", "database.start_failed", "database.back"]


# A server whose data folder is too long for a socket path: pgserver puts the socket in its
# runtime folder instead, which Enzo makes the user's own.
LONG = """
import sys
from pathlib import Path
from pixeltable_pgserver.postgres_server import PostgresServer, get_server
from enzo import bundled_db
bundled_db.keep_private(PostgresServer, bundled_db.runtime_dir())
server = get_server(Path(sys.argv[1]), cleanup_mode="stop")
print(PostgresServer.runtime_path)
print(PostgresServer.lock_path)
print(len(list(PostgresServer.runtime_path.glob("*/.s.PGSQL.5432"))))
"""


@pytest.mark.skipif(os.geteuid() == 0, reason="root's database folder is short (pgdata)")
def test_a_socket_moved_out_of_a_long_data_folder_stays_private(
    tmp_path: Path, request: pytest.FixtureRequest
) -> None:
    pgdata = tmp_path / ("d" * 60) / ("e" * 60) / "postgres"
    pgdata.parent.mkdir(parents=True)
    # Short, whatever pytest's folder is: a socket's path has room for about 100 letters.
    temp = Path(tempfile.mkdtemp(dir="/tmp"))
    request.addfinalizer(lambda: shutil.rmtree(temp, ignore_errors=True))
    temp.chmod(0o777)
    env = {**os.environ, "TMPDIR": str(temp)}
    env.pop("XDG_RUNTIME_DIR", None)
    done = subprocess.run(  # noqa: S603 - this test's own script
        [sys.executable, "-c", LONG, str(pgdata)],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        env=env,
    )
    assert done.returncode == 0, done.stderr
    runtime_line, lock_line, sockets = done.stdout.split()
    runtime, lock = Path(runtime_line), Path(lock_line)
    assert runtime == temp / f"enzo-{os.getuid()}"
    assert lock == runtime / ".lockfile"
    assert runtime.stat().st_mode & 0o777 == 0o700  # no other user reaches the socket
    assert sockets == "1", "the socket went somewhere else"
    assert not (temp / ".lockfile").exists()
    assert stopped(pgdata)


def test_runtime_dir_refuses_a_link_or_a_shared_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))  # open to all: not used
    tmp_path.chmod(0o755)
    made = bundled_db.runtime_dir()
    assert made == tmp_path / f"enzo-{os.getuid()}"
    made.chmod(0o755)
    assert bundled_db.runtime_dir().stat().st_mode & 0o777 == 0o700  # closed again
    made.rmdir()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    made.symlink_to(elsewhere)
    with pytest.raises(RuntimeError, match="not a folder of this user's own"):
        bundled_db.runtime_dir()


def test_root_keeps_its_database_out_of_the_data_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # pgserver opens every folder above the database to all users when run as root.
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    monkeypatch.setattr(bundled_db, "ROOT_DATABASES", tmp_path / "dbs")
    data = tmp_path / "home" / "enzo"
    target = bundled_db.pgdata(data)
    assert target.is_relative_to(tmp_path / "dbs")
    assert not target.is_relative_to(data)
    assert bundled_db.pgdata(tmp_path / "other") != target

    old = data / "postgres"
    old.mkdir(parents=True)
    (old / "PG_VERSION").write_text("16\n")
    (old / "postmaster.pid").write_text(f"{os.getpid()}\n")  # still in use: left alone
    bundled_db._move_old(data, target)
    assert old.is_dir()
    assert not target.exists()
    assert not bundled_db.set_up(data)

    (old / "postmaster.pid").write_text("999999999\n")  # a crash's leftover
    bundled_db._move_old(data, target)
    assert not old.exists()
    assert (target / "PG_VERSION").read_text() == "16\n"
    assert bundled_db.set_up(data)


def test_a_normal_user_keeps_its_database_in_the_data_folder(tmp_path: Path) -> None:
    if os.geteuid() == 0:
        pytest.skip("runs as root")
    assert bundled_db.pgdata(tmp_path) == tmp_path / "postgres"


def test_its_shared_memory_is_in_its_own_folder_from_the_first_start(tmp_path: Path) -> None:
    """Every program of this user can open ``/dev/shm``, a command in its sandbox too."""
    ask = (
        "import asyncio, asyncpg, sys; from pathlib import Path; from enzo import bundled_db\n"
        "async def main(url):\n"
        "    db = await asyncpg.connect(url)\n"
        "    print(await db.fetchval('SHOW dynamic_shared_memory_type'))\n"
        "url = bundled_db.start(Path(sys.argv[1]))\n"
        "asyncio.run(main(url.replace('+asyncpg', '')))"
    )
    done = subprocess.run(  # noqa: S603 - this test's own script
        [sys.executable, "-c", ask, str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.stdout.split()[-1:] == ["mmap"], done.stderr
