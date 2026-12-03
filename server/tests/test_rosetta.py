"""Enzo on the Intel build of Python on an Apple Silicon Mac (under Rosetta): `enzo doctor` says
so with the fix, `enzo update` moves it to a native Python, and search stays honest (#84)."""

import platform
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from enzo import cli, rosetta
from enzo.semantic.index import IndexStatus, status_line


def as_mac(monkeypatch: pytest.MonkeyPatch, *, machine: str, arm64: str | None) -> None:
    """This Python's platform, and what `sysctl -n hw.optional.arm64` answers (None: no such key,
    as on an Intel Mac)."""
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(platform, "machine", lambda: machine)
    monkeypatch.setattr(rosetta, "_sysctl", lambda _name: arm64)


@pytest.mark.parametrize(
    ("machine", "arm64", "expected"),
    [("x86_64", "1", True), ("arm64", "1", False), ("x86_64", None, False), ("x86_64", "0", False)],
)
def test_rosetta_means_intel_python_on_apple_silicon(
    monkeypatch: pytest.MonkeyPatch, machine: str, arm64: str | None, *, expected: bool
) -> None:
    as_mac(monkeypatch, machine=machine, arm64=arm64)
    assert rosetta.under_rosetta() is expected


def test_not_a_mac_is_never_rosetta(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(rosetta, "_sysctl", lambda _name: "1")
    assert rosetta.under_rosetta() is False


def test_doctor_names_rosetta_and_the_fix_for_search_by_meaning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The regression (#84): it said only "no ONNX Runtime build", with nothing to do about it."""
    monkeypatch.setenv("ENZO_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ENZO_EMBEDDINGS", "local")
    as_mac(monkeypatch, machine="x86_64", arm64="1")
    monkeypatch.setitem(sys.modules, "onnxruntime", None)  # no wheel for darwin-x64
    mark, line = cli._check_search()
    assert mark == cli.BAD
    assert "Intel (x86_64) build of Python under Rosetta" in line
    assert "Fix: run `enzo update`" in line
    assert "by their words" in line


def test_doctor_without_onnx_runtime_elsewhere_stays_a_note(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ENZO_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ENZO_EMBEDDINGS", "local")
    as_mac(monkeypatch, machine="x86_64", arm64=None)  # a real Intel Mac: nothing to fix
    monkeypatch.setitem(sys.modules, "onnxruntime", None)
    mark, line = cli._check_search()
    assert mark == cli.NOTE
    assert "Rosetta" not in line


def test_search_status_says_why_and_how_to_fix_under_rosetta(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    status = IndexStatus(
        state="unavailable", model="m", chunks=0, embedded=0, waiting=0, problem="cannot run here"
    )
    monkeypatch.setattr(rosetta, "under_rosetta", lambda: False)
    assert "Rosetta" not in status_line(status)
    monkeypatch.setattr(rosetta, "under_rosetta", lambda: True)
    words = status_line(status)
    assert "Rosetta" in words
    assert "`enzo update`" in words
    assert "by their words" in words


def updating(monkeypatch: pytest.MonkeyPatch, *, translated: bool) -> list[list[str]]:
    ran: list[list[str]] = []

    def call(argv: list[str]) -> int:
        ran.append(argv)
        return 0

    monkeypatch.setattr(shutil, "which", lambda _name: "/fake/uv")
    monkeypatch.setattr(sys, "prefix", "/home/me/.local/share/uv/tools/enzo-agent")
    monkeypatch.setattr(subprocess, "call", call)
    monkeypatch.setattr(cli, "installed_version", lambda: "9.9.9")
    monkeypatch.setattr(rosetta, "under_rosetta", lambda: translated)
    assert cli.update() == 0
    return ran


def test_update_moves_enzo_to_a_native_python_under_rosetta(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ran = updating(monkeypatch, translated=True)
    assert ran == [
        [
            "/fake/uv",
            "tool",
            "install",
            "--upgrade",
            "--python",
            rosetta.ARM64_PYTHON,
            "enzo-agent",
        ]
    ]
    assert "native Apple Silicon Python" in capsys.readouterr().out


def test_update_elsewhere_upgrades_in_place(monkeypatch: pytest.MonkeyPatch) -> None:
    assert updating(monkeypatch, translated=False) == [
        ["/fake/uv", "tool", "upgrade", "enzo-agent"]
    ]


def test_the_arm64_request_is_one_uv_understands() -> None:
    """uv parses it (it lists the download): install.sh and `enzo update` ask for a real one."""
    uv = shutil.which("uv")
    if uv is None:
        pytest.skip("uv is not on PATH")
    found = subprocess.run(  # noqa: S603 - uv itself, fixed arguments
        [uv, "python", "list", rosetta.ARM64_PYTHON, "--all-platforms", "--only-downloads"],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert found.returncode == 0, found.stderr
    assert "macos-aarch64" in found.stdout
    assert rosetta.ARM64_PYTHON in (Path(__file__).parents[2] / "install.sh").read_text()
