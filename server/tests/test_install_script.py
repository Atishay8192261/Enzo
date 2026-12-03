"""``install.sh`` asks uv for a native Python: on an Apple Silicon Mac an arm64 one, even when an
Intel (x86_64) Python is on PATH or the shell runs under Rosetta (#84). The tools are faked on
PATH, and the fake uv records what it was asked."""

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "install.sh"
SH = shutil.which("sh") or "/bin/sh"

FAKE_UV = r"""#!/bin/sh
echo "$*" >> "$FAKE_LOG"
if [ "$1 $2" = "tool dir" ]; then echo "$HOME/.local/bin"; fi
exit 0
"""

# Like macOS: `uname -s` / `uname -m` (x86_64 for a shell under Rosetta); sysctl knows
# hw.optional.arm64 only on Apple Silicon (an Intel Mac answers "unknown oid" and fails).
FAKE_UNAME = '#!/bin/sh\n[ "$1" = "-m" ] && echo "$FAKE_ARCH" || echo "$FAKE_OS"\n'
FAKE_SYSCTL = r"""#!/bin/sh
[ "$1 $2" = "-n hw.optional.arm64" ] && [ -n "$FAKE_ARM64" ] && { echo "$FAKE_ARM64"; exit 0; }
echo "sysctl: unknown oid '$2'" >&2
exit 1
"""


def install(tmp_path: Path, *, os_name: str, arch: str, arm64: str = "") -> list[str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    for name, body in {"uv": FAKE_UV, "uname": FAKE_UNAME, "sysctl": FAKE_SYSCTL}.items():
        (bin_dir / name).write_text(body)
        (bin_dir / name).chmod(0o755)
    log = tmp_path / "uv.log"
    log.unlink(missing_ok=True)
    env = {
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "HOME": str(tmp_path),
        "FAKE_LOG": str(log),
        "FAKE_OS": os_name,
        "FAKE_ARCH": arch,
        "FAKE_ARM64": arm64,
    }
    done = subprocess.run(  # noqa: S603 - our own script, fixed arguments
        [SH, str(SCRIPT)], env=env, capture_output=True, text=True, check=False, timeout=30
    )
    assert done.returncode == 0, done.stderr
    return [line for line in log.read_text().splitlines() if line.startswith("tool install")]


@pytest.mark.parametrize("arch", ["x86_64", "arm64"])
def test_an_apple_silicon_mac_gets_a_native_arm64_python(tmp_path: Path, arch: str) -> None:
    """#84: the shell may itself run under Rosetta (uname says x86_64): the hardware decides."""
    asked = install(tmp_path, os_name="Darwin", arch=arch, arm64="1")
    assert asked == ["tool install --upgrade --python cpython-3.13-macos-aarch64 enzo-agent"]


@pytest.mark.parametrize(
    ("os_name", "arch", "arm64"),
    [("Darwin", "x86_64", ""), ("Darwin", "x86_64", "0"), ("Linux", "x86_64", "")],
)
def test_other_computers_get_any_python_3_13(
    tmp_path: Path, os_name: str, arch: str, arm64: str
) -> None:
    asked = install(tmp_path, os_name=os_name, arch=arch, arm64=arm64)
    assert asked == ["tool install --upgrade --python 3.13 enzo-agent"]
