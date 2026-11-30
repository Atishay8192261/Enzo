"""Check a pgvector library inside a copy of the bundled Postgres (ADR 0016, ADR 0030).

The copy gets the library, a new data folder and a server on a Unix socket; then
``CREATE EXTENSION vector``, a cosine distance and an HNSW index search must give the right
answers. ``--cpu`` runs the server under qemu user-mode emulation of an older CPU (e.g. Nehalem:
no AVX at all), which proves the library does not need the build machine's CPU. ``--expect crash``
turns it around: the check passes only if the server process dies (the wheel's own library,
built with -march=native, as a control that the emulated CPU really lacks those instructions).

The installed pixeltable-pgserver is never changed: everything happens in a temporary copy.
Run it as a normal user (Postgres refuses root). Standard library only.

Usage: python check_pgvector.py [--pgserver DIR] [--lib FILE] [--cpu MODEL] [--expect ok|crash]
"""

import argparse
import contextlib
import importlib.util
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

QUERIES = """
\\set ON_ERROR_STOP on
CREATE EXTENSION vector;
SELECT extversion FROM pg_extension WHERE extname = 'vector';
SELECT round(('[1,2,3]'::vector <=> '[3,2,1]'::vector)::numeric, 6);
CREATE TABLE items (id int PRIMARY KEY, embedding vector(3));
INSERT INTO items SELECT i, ARRAY[i, i % 7, 100 - i]::real[] FROM generate_series(1, 200) AS i;
CREATE INDEX ON items USING hnsw (embedding vector_cosine_ops);
SET enable_seqscan = off;
SELECT id FROM items ORDER BY embedding <=> '[50,1,50]' LIMIT 1;
SELECT round(('[1,2]'::halfvec <-> '[4,6]'::halfvec)::numeric, 3);
"""
# The extension's version, then cos([1,2,3], [3,2,1]) = 10/14, the HNSW search's nearest row
# (the same one an exact scan finds) and the halfvec distance, |(3, 4)| = 5.
EXPECTED_TAIL = ["0.285714", "50", "5.000"]


def main() -> int:
    args = parse()
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        sys.exit("run this as a normal user: Postgres refuses to run as root")
    package = Path(args.pgserver) if args.pgserver else installed_package()
    with tempfile.TemporaryDirectory(prefix="pgvector-check-", dir=args.work) as tmp:
        root = Path(tmp)
        install = copy_install(package, root)
        target = library_path(install)
        if args.lib:
            shutil.copyfile(args.lib, target)
            target.chmod(0o755)
        print(f"library: {args.lib or '(the wheel’s own)'} -> {target}")
        outcome, output = run_server(install, root, args.cpu)
    print(output)
    if args.expect == "crash":
        if outcome == "crashed":
            print("as expected, the server process died on this CPU")
            return 0
        print(f"::warning::expected a crash, got {outcome}: this CPU proves nothing")
        return 0 if args.lenient else 1
    if outcome != "ok":
        print(f"::error::pgvector check failed ({outcome})")
        return 1
    print("pgvector check passed")
    return 0


def parse() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--pgserver", help="the pixeltable_pgserver package folder (default: import)")
    p.add_argument("--lib", help="the vector library to check (default: the wheel's own)")
    p.add_argument("--cpu", help="run Postgres under qemu user mode with this CPU model")
    p.add_argument("--expect", choices=("ok", "crash"), default="ok")
    p.add_argument("--lenient", action="store_true", help="--expect crash: only warn otherwise")
    p.add_argument("--work", help="where the temporary copy goes (default: the temp folder)")
    return p.parse_args()


def installed_package() -> Path:
    spec = importlib.util.find_spec("pixeltable_pgserver")
    if spec is None or spec.origin is None:
        sys.exit("pixeltable-pgserver is not installed in this Python")
    return Path(spec.origin).parent


def copy_install(package: Path, root: Path) -> Path:
    """The Postgres 16 tree, with the libraries its programs find next to the package."""
    install = root / "pixeltable_pgserver" / "pginstall"
    shutil.copytree(package / "pginstall", install, symlinks=True)
    libs = package.parent / "pixeltable_pgserver.libs"  # auditwheel's vendored libraries (Linux)
    if libs.is_dir():
        shutil.copytree(libs, root / "pixeltable_pgserver.libs", symlinks=True)
    return install


def library_path(install: Path) -> Path:
    found = [p for p in (install / "lib" / "postgresql").glob("vector.*") if p.suffix != ".a"]
    if len(found) != 1:
        sys.exit(f"expected one vector library in {install}, found {found}")
    return found[0]


def run_server(install: Path, root: Path, cpu: str | None) -> tuple[str, str]:
    bin_dir = install / "bin"
    data, sock = root / "data", root / "s"
    sock.mkdir()
    subprocess.run(
        [bin_dir / "initdb", "-D", data, "-U", "postgres", "--auth=trust", "-E", "utf8"],
        check=True,
        capture_output=True,
    )
    command = [str(bin_dir / "postgres"), "-D", str(data), "-k", str(sock), "-c", "listen_addresses="]
    if cpu:
        command = [qemu(), "-cpu", cpu, *command]
    log = (root / "server.log").open("w")
    server = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
    try:
        wait_ready(bin_dir, sock, server)
        done = subprocess.run(
            [bin_dir / "psql", "-h", sock, "-U", "postgres", "-At", "-X", "-q", "-d", "postgres"],
            input=QUERIES,
            capture_output=True,
            text=True,
            timeout=600,
            check=False,
        )
        time.sleep(1)  # the postmaster logs a crashed backend a moment later
        server_log = (root / "server.log").read_text(errors="replace")
        lines = done.stdout.split()
        report = f"psql exit {done.returncode}\nout: {lines}\nerr: {done.stderr.strip()}"
        died = [line for line in server_log.splitlines() if "terminated by signal" in line]
        report += "\nserver log: " + ("\n".join(died) or "no process died")
        if "terminated by signal" in server_log or "server closed the connection" in done.stderr:
            return "crashed", report
        if done.returncode != 0 or lines[-3:] != EXPECTED_TAIL:
            return "wrong answers", report
        return "ok", report
    finally:
        server.terminate()
        with contextlib.suppress(subprocess.TimeoutExpired):
            server.wait(60)
        if server.poll() is None:
            server.kill()
        log.close()


def wait_ready(bin_dir: Path, sock: Path, server: subprocess.Popen[bytes]) -> None:
    deadline = time.monotonic() + 300  # emulated, the first start takes a while
    while time.monotonic() < deadline:
        if server.poll() is not None:
            sys.exit(f"the server exited during start (code {server.returncode})")
        ready = subprocess.run(
            [bin_dir / "pg_isready", "-h", sock, "-U", "postgres", "-q"], check=False
        )
        if ready.returncode == 0:
            return
        time.sleep(0.5)
    sys.exit("the server did not start in time")


def qemu() -> str:
    machine = platform.machine().lower()
    name = {"x86_64": "qemu-x86_64", "amd64": "qemu-x86_64", "aarch64": "qemu-aarch64"}.get(machine)
    found = shutil.which(name) if name else None
    if found is None:
        sys.exit(f"--cpu needs qemu user mode for {machine} (apt-get install qemu-user)")
    return found


if __name__ == "__main__":
    sys.exit(main())
