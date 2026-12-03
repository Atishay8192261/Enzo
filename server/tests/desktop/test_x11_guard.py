"""#83: on a Mac (no python-xlib) the X11 tests are skipped, so the rest of the suite runs; on
Linux CI a missing Xlib stops the run instead of skipping quietly (as for the browser tests)."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

SERVER = Path(__file__).parents[2]
#: pytest in a fresh interpreter where ``import Xlib`` fails, as on a Mac.
NO_XLIB = (
    "import sys; sys.modules['Xlib'] = None; import pytest; "
    "sys.exit(pytest.main(['-q', '-p', 'no:cacheprovider', '--collect-only', "
    "'tests/desktop/test_x11.py']))"
)


def collect(ci: bool) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k != "CI"} | ({"CI": "true"} if ci else {})
    return subprocess.run(  # noqa: S603 - this interpreter, fixed arguments
        [sys.executable, "-c", NO_XLIB],
        cwd=SERVER,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def test_without_xlib_the_x11_tests_are_skipped_not_an_error() -> None:
    done = collect(ci=False)
    assert done.returncode == pytest.ExitCode.NO_TESTS_COLLECTED, done.stdout + done.stderr
    assert "python-xlib is installed on Linux only" in done.stdout


@pytest.mark.skipif(sys.platform != "linux", reason="python-xlib is a Linux dependency")
def test_without_xlib_on_linux_ci_the_run_fails() -> None:
    done = collect(ci=True)
    assert done.returncode == pytest.ExitCode.INTERRUPTED, done.stdout + done.stderr
    assert "No module named 'Xlib'" in done.stdout or "import of Xlib halted" in done.stdout
