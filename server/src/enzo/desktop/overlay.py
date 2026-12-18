"""The on-screen sign while Enzo uses the computer (#87): a pill ("Enzo is using Notes · esc
stops") and a ring around the element Enzo acts on, so the user can follow it in the app.

A helper process draws them (AppKit wants the main thread of a process of its own; the gateway's
runs asyncio), told what to show by JSON lines on its stdin and answering each with ``ok`` once
it is drawn. Both never take a click or the keyboard. They hide while Enzo takes a screenshot,
so the brain never sees them. When the helper cannot start or stops answering, the task goes on
without it: the chat still says Enzo is using the computer.

Run as ``python -m enzo.desktop.overlay`` (macOS: AppKit; Linux: X11).
"""

import contextlib
import json
import logging
import os
import select
import subprocess
import sys
import time
from collections.abc import Iterator, Sequence
from typing import IO, Protocol

from enzo.desktop.base import Rect

log = logging.getLogger("enzo.desktop")

#: How long the helper may take to draw a change.
ANSWER_S = 2.0
#: A moment for the screen to drop the sign before a screenshot.
HIDE_S = 0.05


class Signs(Protocol):
    """What Enzo shows on the screen itself while it works (the real one is ``Overlay``)."""

    def sign(self, text: str | None) -> None: ...
    def ring(self, rect: Rect | None) -> None: ...
    def hidden(self) -> contextlib.AbstractContextManager[None]: ...
    def close(self) -> None: ...
    def pids(self) -> frozenset[int]:
        """The processes that draw the sign: a click passes through their windows."""
        ...


class NoSigns:
    """Nothing on the screen (tests)."""

    def sign(self, text: str | None) -> None:
        pass

    def ring(self, rect: Rect | None) -> None:
        pass

    @contextlib.contextmanager
    def hidden(self) -> Iterator[None]:
        yield

    def close(self) -> None:
        pass

    def pids(self) -> frozenset[int]:
        return frozenset()


class Overlay:
    """The helper process, started on the first thing to show. Called from one thread."""

    def __init__(self, argv: Sequence[str] | None = None, answer_s: float = ANSWER_S) -> None:
        self._argv = list(argv or [sys.executable, "-P", "-m", "enzo.desktop.overlay"])
        self._answer_s = answer_s
        self._proc: subprocess.Popen[bytes] | None = None
        self._broken = False
        self._sign: str | None = None
        self._ring: Rect | None = None

    def sign(self, text: str | None) -> None:
        """Sent on every step, even unchanged: it lifts the sign above an app that came up
        over it (X11 without a window manager stacks a raised app on top)."""
        if text is not None or self._sign is not None:
            self._sign = text
            self._send({"sign": text})

    def ring(self, rect: Rect | None) -> None:
        if rect != self._ring:
            self._ring = rect
            self._send({"ring": None if rect is None else [rect.x, rect.y, rect.w, rect.h]})

    @contextlib.contextmanager
    def hidden(self) -> Iterator[None]:
        """Nothing of Enzo's on the screen inside this block (a screenshot)."""
        if self._proc is None:
            yield
            return
        self._send({"hidden": True})
        time.sleep(HIDE_S)
        try:
            yield
        finally:
            self._send({"hidden": False})

    def pids(self) -> frozenset[int]:
        return frozenset() if self._proc is None else frozenset({self._proc.pid})

    def close(self) -> None:
        proc, self._proc = self._proc, None
        self._sign = self._ring = None
        if proc is None:
            return
        with contextlib.suppress(OSError):
            if proc.stdin:
                proc.stdin.close()  # the helper ends at the end of its input
        try:
            proc.wait(timeout=self._answer_s)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        if proc.stdout:
            proc.stdout.close()

    def _send(self, command: dict[str, object]) -> None:
        if self._broken or (self._proc is None and not any(v for v in command.values())):
            return  # nothing to take away from a screen that shows nothing
        try:
            proc = self._proc or self._start()
            assert proc.stdin is not None  # noqa: S101 - opened with pipes
            assert proc.stdout is not None  # noqa: S101
            proc.stdin.write(json.dumps(command).encode() + b"\n")
            proc.stdin.flush()
            if _answer(proc.stdout, self._answer_s) != b"ok":
                msg = "the helper did not answer"
                raise OSError(msg)
        except OSError as exc:
            log.warning("desktop.overlay_failed", extra={"why": str(exc)})
            self._broken = True  # the task goes on without it; the chat still has the sign
            self.close()

    def _start(self) -> subprocess.Popen[bytes]:
        self._proc = subprocess.Popen(  # noqa: S603 - our own module, run by this Python
            self._argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            start_new_session=True,  # Ctrl+C in the terminal reaches the gateway, not this
        )
        return self._proc


def _answer(out: IO[bytes], within: float) -> bytes:
    ready, _, _ = select.select([out], [], [], within)
    return out.readline().strip() if ready else b""


def main() -> None:
    if sys.platform == "darwin":
        from enzo.desktop.overlay_mac import run  # noqa: PLC0415 - one platform each
    elif os.environ.get("DISPLAY"):
        from enzo.desktop.overlay_x11 import run  # noqa: PLC0415
    else:
        return
    run(sys.stdin.buffer, sys.stdout.buffer)


if __name__ == "__main__":
    main()
