"""The bundled Postgres stops when the last Enzo using it exits, even after a gateway was
killed or crashed earlier (its pid stays in pgserver's list otherwise)."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import psutil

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
