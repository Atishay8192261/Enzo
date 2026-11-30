"""X11 tests drive a real X server with a real GTK app (ADR 0035)."""

import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.desktop.xdesk import XDesk, missing, running


@pytest.fixture(scope="session")
def xdesk(tmp_path_factory: pytest.TempPathFactory) -> Iterator[XDesk]:
    """Skip where the X tools are missing; in CI that is a failure, never a silent skip."""
    if (why := missing()) is not None:
        if os.environ.get("CI"):
            pytest.fail(f"CI must run the desktop tests: {why}")
        pytest.skip(why)
    with running(tmp_path_factory.mktemp("xdesk")) as desk:
        yield desk


@pytest.fixture
def x_env(xdesk: XDesk, monkeypatch: pytest.MonkeyPatch) -> XDesk:
    """The X desktop's display and session bus, for code that reads them from the environment."""
    for key, value in xdesk.env.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    return xdesk


@pytest.fixture
def events_file(xdesk: XDesk) -> Path:
    return xdesk.events
