"""The keeper of one command: starts it boxed in, and leaves nothing of it behind (ADR 0116).

Run as ``python -I -S keeper.py`` by ``enzo.boxes.run``, one per command. Standard library only.

- Its input is the lifeline: one JSON line says what to run and what it may touch; then the pipe
  stays open for as long as Enzo wants the command. Enzo closing it, or dying (``kill -9``, out of
  memory), closes the pipe, and the keeper stops everything the command started.
- The keeper is not boxed in itself: it must be able to stop the command. The command cannot
  signal it (macOS; Linux 6.12 and later).
- It ends with the command's exit code (128 + the signal's number when a signal ended it).
"""

import contextlib
import ctypes
import json
import os
import resource
import select
import signal
import struct
import sys
import time
from typing import Any

#: The keeper's own exit code when the box could not be made: the command never started.
NO_BOX = 97
#: How long stopping everything may take before the keeper gives up (a process stuck in the kernel).
STOP_S = 5.0

LINUX = sys.platform.startswith("linux")
_libc = ctypes.CDLL(None, use_errno=True)

# -- Linux: Landlock (files, signals) and seccomp (sockets). No package, no root (kernel docs). --

_CREATE_RULESET, _ADD_RULE, _RESTRICT_SELF = 444, 445, 446  # the same on every architecture
_FS_EXECUTE, _FS_WRITE_FILE, _FS_READ_FILE, _FS_READ_DIR = 1, 2, 4, 8
_FS_CHANGE = 0x1FF0  # remove and make: every kind of entry (bits 4 to 12)
_FS_REFER, _FS_TRUNCATE, _FS_IOCTL_DEV, _FS_UNIX = 1 << 13, 1 << 14, 1 << 15, 1 << 16
_SCOPE_ABSTRACT_UNIX, _SCOPE_SIGNAL = 1, 2
_ON_FILES = _FS_EXECUTE | _FS_WRITE_FILE | _FS_READ_FILE | _FS_TRUNCATE | _FS_IOCTL_DEV | _FS_UNIX
_PR_SET_PDEATHSIG, _PR_SET_SECCOMP, _PR_SET_CHILD_SUBREAPER, _PR_SET_NO_NEW_PRIVS = 1, 22, 36, 38


def _call(*args: Any) -> int:
    done = int(_libc.syscall(*[ctypes.c_long(a) if isinstance(a, int) else a for a in args]))
    if done < 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))
    return done


def landlock_version() -> int:
    """What this kernel's Landlock can do (1 to 9 and up); 0 when it has none."""
    if not LINUX:
        return 0
    try:
        return _call(_CREATE_RULESET, None, 0, 1)
    except OSError:
        return 0


def _landlock(version: int, read: list[str], write: list[str]) -> None:
    """Only ``read`` may be read and run, only ``write`` changed. Listing a folder stays allowed
    everywhere: names can be seen, what is inside the files cannot."""
    handled = _FS_EXECUTE | _FS_WRITE_FILE | _FS_READ_FILE | _FS_CHANGE
    if version >= 2:
        handled |= _FS_REFER
    if version >= 3:
        handled |= _FS_TRUNCATE
    if version >= 9:
        handled |= _FS_UNIX
    scoped = _SCOPE_ABSTRACT_UNIX | _SCOPE_SIGNAL if version >= 6 else 0
    attr = struct.pack("QQQ", handled, 0, scoped)
    size = 24 if version >= 6 else 16 if version >= 4 else 8
    rules = _call(_CREATE_RULESET, ctypes.c_char_p(attr), size, 0)
    for paths, rights in (
        (read, _FS_EXECUTE | _FS_READ_FILE),
        (write, handled & ~_FS_UNIX),
    ):
        for path in paths:
            try:
                fd = os.open(path, os.O_PATH | os.O_CLOEXEC)
            except OSError:  # gone since the list was made
                continue
            try:
                folder = os.path.isdir(f"/proc/self/fd/{fd}")
                allowed = rights if folder else rights & _ON_FILES
                rule = struct.pack("=Qi", allowed & handled, fd)
                _call(_ADD_RULE, rules, 1, ctypes.c_char_p(rule), 0)
            finally:
                os.close(fd)
    _call(_RESTRICT_SELF, rules, 0)
    os.close(rules)


#: Per machine: the audit architecture and the number of ``socket``. ``io_uring_setup`` is 425 on both.
_MACHINES = {"x86_64": (0xC000003E, 41), "aarch64": (0xC00000B7, 198)}


def _seccomp(*, network: bool, unix: bool) -> None:
    """No sockets to other computers (or this one) without ``network``; without ``unix``, none to
    programs outside the box either (the desktop bus or Docker would run things for it)."""
    arch, sock = _MACHINES[os.uname().machine]
    deny, allow = 0x00050000 | 1, 0x7FFF0000  # EPERM
    families = [] if network else [2, 10]  # AF_INET, AF_INET6
    if not unix:
        families.append(1)  # AF_UNIX (socketpair is another call, and stays)
    families += [17, 40]  # raw packets, virtual machine sockets: never
    ld, jeq, jge, ret = 0x20, 0x15, 0x35, 0x06
    n = len(families)
    code = [
        (ld, 0, 0, 4),
        (jeq, 1, 0, arch),
        (ret, 0, 0, deny),  # a 32-bit program has other call numbers: refused whole
        (ld, 0, 0, 0),
        (jge, n + 4, 0, 0x40000000),  # x32: the same
        (jeq, n + 3, 0, 425),  # io_uring opens sockets without calling socket()
        (jeq, 0, n + 1, sock),
        (ld, 0, 0, 16),
        *[(jeq, n - i, 0, family) for i, family in enumerate(families)],
        (ret, 0, 0, allow),
        (ret, 0, 0, deny),
    ]
    raw = b"".join(struct.pack("HBBI", *step) for step in code)
    buf = ctypes.create_string_buffer(raw, len(raw))
    prog = struct.pack("HxxxxxxP", len(code), ctypes.addressof(buf))
    if _libc.prctl(_PR_SET_SECCOMP, 2, ctypes.c_char_p(prog), 0, 0) != 0:
        raise OSError(ctypes.get_errno(), "seccomp")


# -- the command ------------------------------------------------------------------------------


def _start(job: dict[str, Any]) -> int:
    """The command's first process: its own session, boxed in, with no input."""
    argv: list[str] = job["argv"]
    version = landlock_version() if job["box"] else 0
    pid = os.fork()
    if pid:
        return pid
    try:
        os.setsid()
        nothing = os.open(os.devnull, os.O_RDONLY)
        os.dup2(nothing, 0)
        for number in (signal.SIGPIPE, signal.SIGCHLD):
            signal.signal(number, signal.SIG_DFL)
        signal.set_wakeup_fd(-1)
        with contextlib.suppress(ValueError, OSError):  # never above what the user already has
            _, hard = resource.getrlimit(resource.RLIMIT_CORE)
            resource.setrlimit(resource.RLIMIT_CORE, (0, hard))
        if LINUX:
            _libc.prctl(_PR_SET_PDEATHSIG, signal.SIGKILL, 0, 0, 0)
            with contextlib.suppress(OSError), open("/proc/self/oom_score_adj", "w") as f:
                f.write("1000")  # out of memory: this goes first, never Enzo or its database
            if job["box"]:
                if _libc.prctl(_PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
                    raise OSError(ctypes.get_errno(), "no_new_privs")
                _landlock(version, job["read"], job["write"])
                _seccomp(network=job["network"], unix=version >= 9)
        elif job["box"]:
            argv = ["/usr/bin/sandbox-exec", "-p", job["profile"], *argv]
        os.chdir(job["cwd"])
        os.execve(argv[0], argv, job["env"])
    except BaseException as exc:  # noqa: BLE001 - the forked child never returns
        os.write(2, f"Enzo could not make the box: {exc}\n".encode())
    os._exit(NO_BOX)


def _family() -> list[int]:
    """Everything the command started that still runs. The keeper adopts orphans on Linux, so a
    program that left the group (``setsid``, a double fork) is still under it."""
    parents: dict[int, int] = {}
    for name in os.listdir("/proc"):
        if name.isdigit():
            with contextlib.suppress(OSError, IndexError), open(f"/proc/{name}/stat", "rb") as f:
                rest = f.read().rpartition(b")")[2].split()
                if rest[0] != b"Z":
                    parents[int(name)] = int(rest[1])
    found, new = set[int](), {os.getpid()}
    while new:
        new = {pid for pid, parent in parents.items() if parent in new} - found
        found |= new
    return list(found)


def marked(mark: str) -> list[int]:
    """macOS: the processes in the box whose profile refuses to read ``mark``, wherever they went:
    a box is inherited and cannot be left."""
    size = _libc.proc_listallpids(None, 0)
    pids = (ctypes.c_int * (size + 256))()
    count = _libc.proc_listallpids(pids, ctypes.sizeof(pids))
    check = _libc.sandbox_check
    path, no_report = 1, 0x40000000  # SANDBOX_FILTER_PATH, SANDBOX_CHECK_NO_REPORT

    def refused(pid: int, name: str) -> bool:
        return bool(check(pid, b"file-read-data", path | no_report, ctypes.c_char_p(name.encode())))

    return [
        pid
        for pid in pids[:count]
        if pid > 0 and refused(pid, mark) and not refused(pid, "/private/var/enzo-no-box")
    ]


def _stop_all(first: int, mark: str | None) -> bool:
    """Stops everything the command started. True once nothing is left."""
    until = time.monotonic() + STOP_S
    while True:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(first, signal.SIGKILL)
        left = _family() if LINUX else marked(mark) if mark else []
        for number in (signal.SIGSTOP, signal.SIGKILL):  # frozen first: it cannot fork away
            for pid in left:
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.kill(pid, number)
        with contextlib.suppress(ChildProcessError):
            while os.waitpid(-1, os.WNOHANG)[0]:
                pass
        if not left:
            return True
        if time.monotonic() > until:
            return False
        time.sleep(0.005)


def main() -> int:
    line = b""
    while not line.endswith(b"\n"):
        block = os.read(0, 65536)
        if not block:  # Enzo went away before it said what to run
            return NO_BOX
        line += block
    job = json.loads(line)
    if LINUX:
        _libc.prctl(_PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0)
    for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(number, signal.SIG_IGN)  # the lifeline alone says when to stop
    woken, wake = os.pipe()
    os.set_blocking(wake, False)
    signal.signal(signal.SIGCHLD, lambda *_: None)
    signal.set_wakeup_fd(wake, warn_on_full_buffer=False)
    first = _start(job)
    code: int | None = None
    while code is None:
        ready, _, _ = select.select([0, woken], [], [])
        if woken in ready:
            os.read(woken, 4096)
            with contextlib.suppress(ChildProcessError):
                while (done := os.waitpid(-1, os.WNOHANG))[0]:
                    if done[0] == first:
                        code = os.waitstatus_to_exitcode(done[1])
        if 0 in ready and not os.read(0, 4096):
            break
    _stop_all(first, job.get("mark"))
    if code is None:
        return 128 + signal.SIGKILL
    return code if code >= 0 else 128 - code


if __name__ == "__main__":
    sys.exit(main())
