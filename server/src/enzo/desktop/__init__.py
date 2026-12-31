"""Enzo uses the user's desktop apps: approved once per task, its own yes for what matters.

ADR 0035 records the design. ``backend()`` picks this computer's: macOS, or Linux on X11.
"""

import sys
from collections.abc import Callable
from typing import NoReturn

from enzo.desktop.base import (
    App,
    Backend,
    Button,
    Capture,
    Check,
    Combo,
    DesktopError,
    Readiness,
    Rect,
    StopKey,
    Tree,
    Window,
)


def backend() -> Backend:
    """This computer's desktop. Imported only when used: each needs its own system's packages."""
    if sys.platform == "darwin":
        from enzo.desktop.mac import MacBackend  # noqa: PLC0415

        return MacBackend()
    if sys.platform.startswith("linux"):
        from enzo.desktop.x11 import X11Backend  # noqa: PLC0415

        return X11Backend()
    return Unsupported()


def readiness() -> Readiness:
    """What ``enzo doctor`` shows: whether Enzo can use this computer's desktop."""
    try:
        found = backend()
    except (ImportError, OSError) as exc:
        return Readiness(sys.platform, (Check(ok=False, line=f"Desktop control: {exc}"),))
    try:
        return found.readiness()
    finally:
        found.close()


class Unsupported:
    """A system Enzo cannot drive yet (Windows)."""

    label = sys.platform
    primary = "ctrl"
    _WHY = "Enzo can use desktop apps on macOS and on Linux with X11 only"

    def readiness(self) -> Readiness:
        return Readiness(self.label, (Check(ok=False, line=f"{self._WHY}."),))

    def ask(self) -> bool:
        return False

    def _no(self, *_args: object, **_kw: object) -> NoReturn:
        raise DesktopError(self._WHY)

    screen = capture = windows = apps = frontmost = activate = launch = installed = _no
    tree = click = type_text = press = scroll = _no

    def release(self) -> None:
        return None

    def listen_stop(self, _on_stop: Callable[[], None]) -> StopKey | None:
        return None

    def close(self) -> None:
        return None


__all__ = [
    "App",
    "Backend",
    "Button",
    "Capture",
    "Combo",
    "DesktopError",
    "Readiness",
    "Rect",
    "Tree",
    "Window",
    "backend",
    "readiness",
]
