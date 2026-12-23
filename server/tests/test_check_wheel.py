"""The release's wheel check: it finds a bad wheel, and never prints what the release info holds."""

import json
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).parents[2] / ".github" / "release" / "check_wheel.py"
TARGETS = ("darwin-arm64", "linux-arm64", "linux-x64")
FILES = ("enzo/webapp/index.html", "enzo/migrations/env.py", "enzo/brain/brains.toml")
GOOGLE = {"client_id": "made-up-id", "client_secret": "made-up-value"}


def check(
    tmp_path: Path, *, tui: tuple[str, ...] = TARGETS, files: tuple[str, ...] = FILES
) -> subprocess.CompletedProcess[str]:
    meta: dict[str, Any] = {
        "tui": dict.fromkeys(tui, "aa"),
        "pgvector": {"builds": dict.fromkeys(TARGETS, "bb")},
        "google_client": GOOGLE,
    }
    wheel = tmp_path / "enzo.whl"
    with zipfile.ZipFile(wheel, "w") as z:
        z.writestr("enzo/_release.json", json.dumps(meta))
        for name in files:
            z.writestr(name, "")
    return subprocess.run(  # noqa: S603 - our own script
        [sys.executable, str(SCRIPT), str(wheel)], capture_output=True, text=True, check=False
    )


def test_a_whole_wheel_passes(tmp_path: Path) -> None:
    out = check(tmp_path)
    assert (out.returncode, out.stdout) == (0, "wheel ok: 4 files\n")


@pytest.mark.parametrize(
    ("bad", "says"),
    [({"tui": TARGETS[:2]}, "tui has builds for"), ({"files": FILES[1:]}, "index.html missing")],
)
def test_a_bad_wheel_stops_the_release_without_printing_the_values(
    tmp_path: Path, bad: dict[str, tuple[str, ...]], says: str
) -> None:
    out = check(tmp_path, **bad)
    assert out.returncode == 1
    assert says in out.stderr
    assert not any(value in out.stdout + out.stderr for value in GOOGLE.values())


def test_a_wheel_over_its_size_limit_stops_the_release(tmp_path: Path) -> None:
    heavy = tmp_path / "enzo.whl"
    heavy.write_bytes(b"0" * 4_000_001)
    out = subprocess.run(  # noqa: S603 - our own script
        [sys.executable, str(SCRIPT), str(heavy)], capture_output=True, text=True, check=False
    )
    assert out.returncode == 1
    assert "over its limit" in out.stderr
