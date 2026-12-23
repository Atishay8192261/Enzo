"""The release step that puts Enzo's Google sign-in in the package (ADR 0112)."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[2] / ".github" / "release" / "pin_sign_in.py"
ID = "12-enzo.apps.googleusercontent.com"
SECRET = "GOCSPX-made-up-for-this-test"


def pin(tmp_path: Path, **env: str) -> tuple[subprocess.CompletedProcess[str], dict[str, object]]:
    out = tmp_path / "server" / "src" / "enzo" / "_release.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"version": "9", "tui": {}}))
    done = subprocess.run(  # noqa: S603 - our own script
        [sys.executable, str(SCRIPT)],
        check=False,
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
    )
    return done, json.loads(out.read_text())


def test_it_adds_the_client_and_never_prints_it(tmp_path: Path) -> None:
    done, meta = pin(tmp_path, ENZO_GOOGLE_CLIENT_ID=ID, ENZO_GOOGLE_CLIENT_SECRET=f"{SECRET}\n")
    assert done.returncode == 0, done.stderr
    assert meta["google_client"] == {"client_id": ID, "client_secret": SECRET}
    assert (meta["version"], meta["tui"]) == ("9", {})
    assert SECRET not in done.stdout + done.stderr
    assert ID not in done.stdout + done.stderr


def test_without_values_the_build_goes_on_without_it(tmp_path: Path) -> None:
    done, meta = pin(tmp_path, ENZO_GOOGLE_CLIENT_ID="", ENZO_GOOGLE_CLIENT_SECRET="")
    assert done.returncode == 0
    assert "::warning::" in done.stdout
    assert "google_client" not in meta


@pytest.mark.parametrize(
    "env",
    [
        {"ENZO_GOOGLE_CLIENT_ID": ID},
        {"ENZO_GOOGLE_CLIENT_SECRET": SECRET},
        {"ENZO_GOOGLE_CLIENT_ID": SECRET, "ENZO_GOOGLE_CLIENT_SECRET": ID},
    ],
)
def test_a_half_or_swapped_client_stops_the_release(tmp_path: Path, env: dict[str, str]) -> None:
    done, meta = pin(tmp_path, **env)
    assert done.returncode != 0
    assert "google_client" not in meta
    assert SECRET not in done.stdout + done.stderr
