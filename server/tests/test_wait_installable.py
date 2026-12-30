"""The release's wait for PyPI: it sees the new version whatever Python the release runs on (the
runner's own is older than the one Enzo needs)."""

import os
import subprocess
import threading
import zipfile
from collections.abc import Iterator
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[2] / ".github" / "release" / "wait_installable.sh"
SYSTEM = {**os.environ, "PATH": "/usr/bin:/bin"}
#: No Python that could run this test is new enough for it.
NEEDS = ">=3.99"


class _Quiet(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        """Quiet."""


@pytest.fixture
def index(tmp_path: Path) -> Iterator[str]:
    """A package index with enzo-agent 9.9.9 on it."""
    folder = tmp_path / "enzo-agent"
    folder.mkdir()
    wheel = folder / "enzo_agent-9.9.9-py3-none-any.whl"
    info = "enzo_agent-9.9.9.dist-info"
    with zipfile.ZipFile(wheel, "w") as z:
        z.writestr(
            f"{info}/METADATA",
            f"Metadata-Version: 2.1\nName: enzo-agent\nVersion: 9.9.9\nRequires-Python: {NEEDS}\n",
        )
        z.writestr(
            f"{info}/WHEEL", "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
        )
        z.writestr(f"{info}/RECORD", "")
    needs = NEEDS.replace(">", "&gt;")
    (folder / "index.html").write_text(
        f'<!doctype html><a href="{wheel.name}" data-requires-python="{needs}">{wheel.name}</a>'
    )
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(_Quiet, directory=str(tmp_path)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/"
    finally:
        server.shutdown()
        server.server_close()


def wait(index: str, version: str) -> subprocess.CompletedProcess[str]:
    pip = subprocess.run(
        ["python3", "-m", "pip", "--version"],  # noqa: S607 - the system's own, as in the release
        env=SYSTEM,
        capture_output=True,
        check=False,
    )
    if pip.returncode != 0:
        pytest.skip("the system's Python has no pip")
    return subprocess.run(  # noqa: S603 - our own script
        ["/bin/sh", str(SCRIPT), version, "2", "0"],
        env={**SYSTEM, "ENZO_INDEX_URL": index, "NO_PROXY": "127.0.0.1"},
        capture_output=True,
        text=True,
        check=False,
    )


def test_a_version_that_needs_a_newer_python_is_seen(index: str) -> None:
    done = wait(index, "9.9.9")
    assert done.returncode == 0, done.stderr
    assert "enzo-agent 9.9.9 can be downloaded" in done.stdout


def test_a_version_that_is_not_there_yet_is_waited_for_then_said(index: str) -> None:
    done = wait(index, "9.9.10")
    assert done.returncode == 1
    assert "enzo-agent 9.9.10 not on" in done.stdout
    assert "still can't be downloaded" in done.stderr
