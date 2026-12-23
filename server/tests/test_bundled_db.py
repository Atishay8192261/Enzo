"""The bundled Postgres stops when the last Enzo using it exits, even after a gateway was
killed or crashed earlier (its pid stays in pgserver's list otherwise)."""

import json
import os
import subprocess
import sys
import tempfile
import time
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


# A gateway's database dies under it (killed); the same address must answer again, and a normal
# exit must still stop it.
DIES = """
import asyncio, os, signal, sys, time
from pathlib import Path
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from enzo import bundled_db

data = Path(sys.argv[1])
url = bundled_db.start(data)
if sys.argv[2] == "watched":
    bundled_db.keep_running(data, every_s=0.2)

async def main():
    engine = create_async_engine(url, pool_pre_ping=True)
    async with engine.connect() as c:
        await c.execute(text("SELECT 1"))
    pid = (bundled_db.pgdata(data) / "postmaster.pid").read_text().split()[0]
    os.kill(int(pid), signal.SIGKILL)
    until = time.monotonic() + (20 if sys.argv[2] == "watched" else 3)
    while time.monotonic() < until:
        await asyncio.sleep(0.3)
        try:
            async with engine.connect() as c:
                await c.execute(text("SELECT 1"))
        except Exception:
            continue
        print("answers again")
        break
    await engine.dispose()

asyncio.run(main())
"""


def test_a_database_that_dies_under_the_gateway_comes_back(tmp_path: Path) -> None:
    pgdata = bundled_db.pgdata(tmp_path)
    done = subprocess.run(  # noqa: S603 - this test's own script
        [sys.executable, "-c", DIES, str(tmp_path), "watched"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert (done.returncode, done.stdout) == (0, "answers again\n"), done.stderr
    assert stopped(pgdata), "the watch kept Postgres on after a normal exit"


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
def test_a_socket_moved_out_of_a_long_data_folder_stays_private(tmp_path: Path) -> None:
    pgdata = tmp_path / ("d" * 60) / ("e" * 60) / "postgres"
    pgdata.parent.mkdir(parents=True)
    temp = tmp_path / "t"
    temp.mkdir(mode=0o777)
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
