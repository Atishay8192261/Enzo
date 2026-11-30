"""A real Linux desktop for tests: Xvfb, a D-Bus session, the accessibility bus and the Postbox
app (ADR 0035). Used by the X11 tests and by live checks (``python -m tests.desktop.xdesk``)."""
# ruff: noqa: S108, S603, S607 - a test desktop: fixed tools, and X's own socket paths

import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

POSTBOX = Path(__file__).with_name("postbox.py")
LAUNCHERS = ("/usr/libexec/at-spi-bus-launcher", "/usr/lib/at-spi2-core/at-spi-bus-launcher")
PYTHONS = ("/usr/bin/python3", "/usr/bin/python3.12", "/usr/bin/python3.13", "/usr/bin/python3.11")


@dataclass
class XDesk:
    display: str
    dbus: str
    events: Path
    app_pid: int

    @property
    def env(self) -> dict[str, str]:
        return {"DISPLAY": self.display, "DBUS_SESSION_BUS_ADDRESS": self.dbus}

    def sent(self) -> list[dict[str, object]]:
        if not self.events.exists():
            return []
        lines = self.events.read_text(encoding="utf-8").splitlines()
        return [e for e in map(json.loads, lines) if e.get("event") == "send"]

    def user_presses(self, key: str) -> None:
        """The user presses a key (xdotool: a client of its own, not Enzo)."""
        subprocess.run(["xdotool", "key", key], env={**os.environ, **self.env}, check=True)


def missing() -> str | None:
    """What this machine lacks for a real X desktop, or None."""
    for tool in ("Xvfb", "dbus-daemon", "xdotool"):
        if shutil.which(tool) is None:
            return f"{tool} is not installed"
    if not any(Path(p).exists() for p in LAUNCHERS):
        return "at-spi2-core is not installed"
    if gtk_python() is None:
        return "no system Python with GTK 3 (python3-gi, gir1.2-gtk-3.0)"
    return None


def gtk_python() -> str | None:
    check = "import gi; gi.require_version('Gtk', '3.0'); from gi.repository import Gtk"
    for python in PYTHONS:
        if Path(python).exists():
            done = subprocess.run(
                [python, "-I", "-c", check], capture_output=True, check=False, timeout=20
            )
            if done.returncode == 0:
                return python
    return None


def _free_display() -> int:
    for n in range(140, 199):
        if not Path(f"/tmp/.X{n}-lock").exists() and not Path(f"/tmp/.X11-unix/X{n}").exists():
            return n
    msg = "no free X display number"
    raise RuntimeError(msg)


def _wait(check: object, what: str, timeout: float = 20) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if check():  # type: ignore[operator]
            return
        time.sleep(0.1)
    msg = f"{what} did not start"
    raise RuntimeError(msg)


@contextlib.contextmanager
def running(folder: Path, *, size: str = "1280x800") -> Iterator[XDesk]:
    """Start the desktop and Postbox in front; stop everything after."""
    n = _free_display()
    procs: list[subprocess.Popen[bytes]] = []

    def start(
        argv: list[str], env: dict[str, str] | None = None, **kw: object
    ) -> subprocess.Popen[bytes]:
        proc: subprocess.Popen[bytes] = subprocess.Popen(
            argv, env=env, start_new_session=True, **kw
        )  # type: ignore[call-overload]
        procs.append(proc)
        return proc

    try:
        start(
            ["Xvfb", f":{n}", "-screen", "0", f"{size}x24", "-nolisten", "tcp"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        _wait(lambda: Path(f"/tmp/.X11-unix/X{n}").exists(), "Xvfb")
        bus = start(
            ["dbus-daemon", "--session", "--nofork", "--print-address=1"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        assert bus.stdout is not None
        address = bus.stdout.readline().decode().strip()
        bus.stdout.close()
        env = {**os.environ, "DISPLAY": f":{n}", "DBUS_SESSION_BUS_ADDRESS": address}
        env.pop("WAYLAND_DISPLAY", None)
        env.pop("NO_AT_BRIDGE", None)
        launcher = next(p for p in LAUNCHERS if Path(p).exists())
        start(
            [launcher, "--launch-immediately"],
            env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        time.sleep(0.5)
        events = folder / "postbox.jsonl"
        python = gtk_python()
        assert python is not None
        app = start(
            [python, "-I", str(POSTBOX), str(events)],
            env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        _wait(lambda: events.exists() and "ready" in events.read_text(), "Postbox")
        yield XDesk(f":{n}", address, events, app.pid)
    finally:
        for proc in reversed(procs):
            with contextlib.suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGTERM)
        for proc in procs:
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()


if __name__ == "__main__":
    # A live check's desktop: prints its environment, runs until Ctrl+C.
    with running(Path(sys.argv[1])) as desk:
        print(f"export DISPLAY={desk.display} DBUS_SESSION_BUS_ADDRESS='{desk.dbus}'", flush=True)
        with contextlib.suppress(KeyboardInterrupt):
            signal.pause()
