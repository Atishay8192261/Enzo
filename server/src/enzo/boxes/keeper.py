"""The keeper of one command: starts it, and leaves nothing of it running (ADR 0039 #5).

Run as ``python -I -S keeper.py`` by ``enzo.tools.shell.run``, one per command. Standard library
only: it runs without Enzo's packages, so it starts in milliseconds and stays small.

Its input is the lifeline. One JSON line says what to run; then the pipe stays open for as long as
Enzo wants the command. When it closes, because the command ran too long, the user stopped the
turn, or Enzo itself died (``kill -9``, out of memory: no code of Enzo's runs any more), the keeper
stops everything the command started. A command can still kill its keeper (it runs as the same
user), so the keeper first tells Enzo the command's process, and Enzo then stops what is left.

It ends with the command's exit code, 128 + the signal's number when a signal ended it, as a shell
says it.
"""

import contextlib
import ctypes
import json
import os
import select
import signal
import sys
import time
from typing import Any

#: The keeper's exit code when the command could not be started.
NOT_STARTED = 97
#: How long stopping everything may take (a program stuck in the kernel cannot be killed).
STOP_S = 5.0

LINUX = sys.platform.startswith("linux")
_PR_SET_PDEATHSIG, _PR_SET_CHILD_SUBREAPER = 1, 36


def _prctl(option: int, value: int) -> None:
    ctypes.CDLL(None).prctl(option, value, 0, 0, 0)


def _start(job: dict[str, Any]) -> int:
    """Starts the command in its own session, with no input. Its output is the keeper's own."""
    pid = os.fork()
    if pid:
        return pid
    try:
        os.setsid()
        os.dup2(os.open(os.devnull, os.O_RDONLY), 0)
        os.set_inheritable(job["tell"], False)
        signal.set_wakeup_fd(-1)
        for number in (signal.SIGPIPE, signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(number, signal.SIG_DFL)
        if LINUX:
            _prctl(_PR_SET_PDEATHSIG, signal.SIGKILL)  # should the keeper itself be killed
            with contextlib.suppress(OSError), open("/proc/self/oom_score_adj", "w") as f:
                f.write("1000")  # out of memory: this goes first, never Enzo or its database
        os.chdir(job["folder"])
        os.execve("/bin/sh", ["/bin/sh", "-c", job["command"]], job["env"])  # noqa: S606
    except BaseException as exc:  # the forked child must never return
        os.write(2, f"Enzo could not start the command: {exc}\n".encode())
    os._exit(NOT_STARTED)


def _family() -> list[int]:
    """Everything still running under the keeper (Linux). It adopts orphans, so a program that left
    the group (``setsid``, a double fork) is still here, whatever it did to its environment."""
    parents: dict[int, int] = {}
    for name in os.listdir("/proc"):
        if name.isdigit():
            with contextlib.suppress(OSError, IndexError), open(f"/proc/{name}/stat", "rb") as f:
                state, parent = f.read().rpartition(b")")[2].split()[:2]
                if state != b"Z":
                    parents[int(name)] = int(parent)
    found: set[int] = set()
    new = {os.getpid()}
    while new:
        new = {pid for pid, parent in parents.items() if parent in new} - found
        found |= new
    return list(found)


def _stop_all(first: int) -> None:
    """Stops everything the command started, and looks again until nothing is left."""
    until = time.monotonic() + STOP_S
    while True:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(first, signal.SIGKILL)
        left = _family() if LINUX else []
        for number in (signal.SIGSTOP, signal.SIGKILL):  # all frozen first: none can fork away
            for pid in left:
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.kill(pid, number)
        with contextlib.suppress(ChildProcessError):
            while os.waitpid(-1, os.WNOHANG)[0]:
                pass
        if not left or time.monotonic() > until:
            return
        time.sleep(0.005)


def main() -> int:
    line = b""
    while not line.endswith(b"\n"):
        block = os.read(0, 65536)
        if not block:  # Enzo went away before it said what to run
            return NOT_STARTED
        line += block
    if LINUX:
        _prctl(_PR_SET_CHILD_SUBREAPER, 1)
    for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(number, signal.SIG_IGN)  # only the lifeline says when to stop
    ended, wake = os.pipe()
    os.set_blocking(wake, False)
    signal.signal(signal.SIGCHLD, lambda *_: None)
    signal.set_wakeup_fd(wake, warn_on_full_buffer=False)
    job = json.loads(line)
    first = _start(job)
    with contextlib.suppress(OSError):  # Enzo died just now: the lifeline says so below
        os.write(job["tell"], f"{first}\n".encode())
    os.close(job["tell"])
    code: int | None = None
    while code is None:
        ready, _, _ = select.select([0, ended], [], [])
        if ended in ready:
            os.read(ended, 4096)
            with contextlib.suppress(ChildProcessError):
                while (done := os.waitpid(-1, os.WNOHANG))[0]:
                    if done[0] == first:
                        code = os.waitstatus_to_exitcode(done[1])
        if 0 in ready and not os.read(0, 4096):
            break
    _stop_all(first)
    if code is None:
        return 128 + signal.SIGKILL
    return code if code >= 0 else 128 - code


if __name__ == "__main__":
    sys.exit(main())
