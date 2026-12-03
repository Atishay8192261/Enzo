"""Enzo on the Intel (x86_64) build of Python on an Apple Silicon Mac, run under Rosetta (#84).

It works, but ONNX Runtime ships no build for darwin-x64, so search by meaning cannot run. The
fix is a native arm64 Python: install.sh asks uv for one on Apple Silicon, and `enzo update`
moves an install made before that onto one (ADR 0048).
"""

import platform
import subprocess
import sys

#: What install.sh and `enzo update` ask uv for on Apple Silicon (uv downloads it if needed).
ARM64_PYTHON = "cpython-3.13-macos-aarch64"


def under_rosetta() -> bool:
    """This Python is the Intel build, on a Mac whose processor is Apple Silicon."""
    if sys.platform != "darwin" or platform.machine() != "x86_64":
        return False
    return _sysctl("hw.optional.arm64") == "1"


def _sysctl(name: str) -> str | None:
    """A sysctl value, or None when this Mac has no such key (an Intel Mac lacks this one)."""
    try:
        found = subprocess.run(  # noqa: S603 - Apple's own tool, fixed arguments
            ["/usr/sbin/sysctl", "-n", name],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return found.stdout.strip() if found.returncode == 0 else None
