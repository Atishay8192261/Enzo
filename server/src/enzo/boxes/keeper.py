"""The keeper of one command: starts it, and leaves nothing of it running (ADR 0118).

Run as ``python -I -S keeper.py`` by ``enzo.tools.shell.run``, one per command. Standard library
only: it runs without Enzo's packages, so it starts in milliseconds and stays small.

Its input is the lifeline. One JSON line says what to run; then the pipe stays open for as long as
Enzo wants the command. When it closes, because the command ran too long, the user stopped the
turn, or Enzo itself died (``kill -9``, out of memory: no code of Enzo's runs any more), the keeper
stops everything the command started. Where the system cannot keep the command from killing its
keeper (Linux before 6.12), Enzo stops what is left, from the process the keeper wrote down.

It ends with the command's exit code, 128 + the signal's number when a signal ended it, as a shell
says it.

The command runs in a box: what it may touch is listed in the line, and the system refuses the
rest to it and to everything it starts (Landlock and seccomp on Linux, Seatbelt on macOS). The
keeper stays outside, so it can stop the command. Its folder on disk (``enzo.boxes.boxes``) is
locked while it works and deleted by it once nothing of the command is left.
"""

import contextlib
import ctypes
import fcntl
import json
import os
import select
import signal
import struct
import sys
import time
from typing import Any

#: The keeper's exit code when the command could not be started.
NOT_STARTED = 97
#: How long stopping everything may take (a program stuck in the kernel cannot be killed).
STOP_S = 5.0

LINUX = sys.platform.startswith("linux")
_libc = ctypes.CDLL(None, use_errno=True)

# -- Linux: Landlock (files, signals) and seccomp (sockets). No package, no root (kernel docs). --

_CREATE_RULESET, _ADD_RULE, _RESTRICT_SELF = 444, 445, 446  # the same on every architecture
_FS_EXECUTE, _FS_WRITE_FILE, _FS_READ_FILE, _FS_READ_DIR = 1, 2, 4, 8
_FS_CHANGE = 0x1FF0  # remove and make: every kind of entry (bits 4 to 12)
_FS_REFER, _FS_TRUNCATE, _FS_IOCTL_DEV, _FS_UNIX = 1 << 13, 1 << 14, 1 << 15, 1 << 16
_SCOPE_ABSTRACT_UNIX, _SCOPE_SIGNAL = 1, 2
_NET_CONNECT_TCP = 2
#: The internet without this computer's own programs: Linux tells connections apart by port only
#: (Landlock 4, Linux 6.7). The web, its names over TCP, and git.
INTERNET_PORTS = (80, 443, 53, 9418)
_ON_FILES = _FS_EXECUTE | _FS_WRITE_FILE | _FS_READ_FILE | _FS_TRUNCATE | _FS_IOCTL_DEV | _FS_UNIX
_PR_SET_PDEATHSIG, _PR_SET_SECCOMP, _PR_SET_CHILD_SUBREAPER, _PR_SET_NO_NEW_PRIVS = 1, 22, 36, 38


def _call(*args: object) -> int:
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


def _landlock(version: int, read: list[str], write: list[str], *, few_ports: bool) -> None:
    """Only ``read`` may be read and run, only ``write`` changed. Listing a folder stays allowed
    everywhere: names can be seen, what is inside the files cannot. ``few_ports``: connect only to
    ``INTERNET_PORTS``."""
    handled = _FS_EXECUTE | _FS_WRITE_FILE | _FS_READ_FILE | _FS_CHANGE
    if version >= 2:
        handled |= _FS_REFER
    if version >= 3:
        handled |= _FS_TRUNCATE
    if version >= 9:
        handled |= _FS_UNIX
    scoped = _SCOPE_ABSTRACT_UNIX | _SCOPE_SIGNAL if version >= 6 else 0
    ports = INTERNET_PORTS if few_ports and version >= 4 else ()
    attr = struct.pack("QQQ", handled, _NET_CONNECT_TCP if ports else 0, scoped)
    size = 24 if version >= 6 else 16 if version >= 4 else 8
    rules = _call(_CREATE_RULESET, ctypes.c_char_p(attr), size, 0)
    for paths, rights in (
        (read, _FS_EXECUTE | _FS_READ_FILE),
        (write, handled & ~_FS_UNIX),
    ):
        for path in paths:
            try:
                fd = os.open(path, os.O_PATH | os.O_CLOEXEC | os.O_NOFOLLOW)
            except OSError:  # gone since the list was made
                continue
            try:
                if os.readlink(f"/proc/self/fd/{fd}") != path:  # a link now stands in its way
                    continue
                folder = os.path.isdir(f"/proc/self/fd/{fd}")
                allowed = rights if folder else rights & _ON_FILES
                rule = struct.pack("=Qi", allowed & handled, fd)
                _call(_ADD_RULE, rules, 1, ctypes.c_char_p(rule), 0)
            finally:
                os.close(fd)
    for port in ports:
        _call(_ADD_RULE, rules, 2, ctypes.c_char_p(struct.pack("QQ", _NET_CONNECT_TCP, port)), 0)
    _call(_RESTRICT_SELF, rules, 0)
    os.close(rules)


#: Per machine: its audit architecture and its numbers of ``socket``, ``sendto``, ``sendmsg`` and
#: ``sendmmsg``.
MACHINES = {
    "x86_64": (0xC000003E, 41, 44, 46, 307),
    "aarch64": (0xC00000B7, 198, 206, 211, 269),
}


def _seccomp(*, network: bool, few_ports: bool, unix: bool) -> None:
    """No sockets to other computers (or this one) without ``network``; without ``unix``, none to
    programs outside the box either (the desktop bus or Docker would run things for it).
    ``few_ports``: also none of the ways to connect that Landlock's port rules do not see."""
    arch, sock, sendto, sendmsg, sendmmsg = MACHINES[os.uname().machine]
    families = [] if network else [2, 10]  # AF_INET, AF_INET6
    if not unix:
        families.append(1)  # AF_UNIX (socketpair is another call, and stays)
    families += [17, 40]  # raw packets, virtual machine sockets: never
    ld, jeq, jset, jge, ret = 0x20, 0x15, 0x45, 0x35, 0x06
    deny = -1  # a jump to the last line, which refuses
    number, of_arch, first, third, fourth = 0, 4, 16, 32, 40  # where the filter finds them

    def when(call: int, body: list[tuple[int, int, int, int]]) -> list[tuple[int, int, int, int]]:
        return [(jeq, 0, len(body) + 1, call), *body, (ret, 0, 0, allow)]

    allow = 0x7FFF0000
    checks = [(ld, 0, 0, first), *[(jeq, deny, 0, family) for family in families]]
    if few_ports:  # multipath TCP and SCTP; and TCP that connects while it sends (MSG_FASTOPEN)
        checks += [(ld, 0, 0, third), (jeq, deny, 0, 262), (jeq, deny, 0, 132)]
    code = [
        (ld, 0, 0, of_arch),
        (jeq, 0, deny, arch),  # a 32-bit program has other call numbers: refused whole
        (ld, 0, 0, number),
        (jge, deny, 0, 0x40000000),  # x32: the same
        (jeq, deny, 0, 425),  # io_uring_setup, everywhere: opens sockets without socket()
        *when(sock, checks),
    ]
    if few_ports:
        for call, flags in ((sendto, fourth), (sendmsg, third), (sendmmsg, fourth)):
            code += when(call, [(ld, 0, 0, flags), (jset, deny, 0, 0x20000000)])
    code += [(ret, 0, 0, allow), (ret, 0, 0, 0x00050000 | 1)]  # EPERM
    last = len(code) - 1
    raw = b"".join(
        struct.pack("HBBI", op, *(last - at - 1 if j == deny else j for j in (yes, no)), value)
        for at, (op, yes, no, value) in enumerate(code)
    )
    buf = ctypes.create_string_buffer(raw, len(raw))
    prog = struct.pack("HxxxxxxP", len(code), ctypes.addressof(buf))
    if _libc.prctl(_PR_SET_SECCOMP, 2, ctypes.c_char_p(prog), 0, 0) != 0:
        raise OSError(ctypes.get_errno(), "seccomp")


# -- the command ------------------------------------------------------------------------------


def _start(job: dict[str, Any]) -> int:
    """Starts the command in its own session and box, with no input. Its output is the keeper's.
    ``job["box"]`` is None when the user said yes to running it outside the box."""
    argv = ["/bin/sh", "-c", job["command"]]
    box = job["box"]
    pid = os.fork()
    if pid:
        return pid
    try:
        os.setsid()
        os.dup2(os.open(os.devnull, os.O_RDONLY), 0)
        signal.set_wakeup_fd(-1)
        for number in (signal.SIGPIPE, signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(number, signal.SIG_DFL)
        if LINUX:
            _libc.prctl(
                _PR_SET_PDEATHSIG, signal.SIGKILL, 0, 0, 0
            )  # should the keeper itself be killed
            with contextlib.suppress(OSError), open("/proc/self/oom_score_adj", "w") as f:
                f.write("1000")  # out of memory: this goes first, never Enzo or its database
            if box is not None:
                version = landlock_version()
                if version == 0 or _libc.prctl(_PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
                    raise OSError(ctypes.get_errno(), "this system has no sandbox")
                few = box["internet"] and not box["this_computer"]
                network = box["internet"] or box["this_computer"]
                _landlock(version, box["read"], box["write"], few_ports=few)
                _seccomp(network=network, few_ports=few, unix=version >= 9)
        elif box is not None:
            argv = ["/usr/bin/sandbox-exec", "-p", box["profile"], *argv]
        os.chdir(job["folder"])
        os.execve(argv[0], argv, job["env"])  # noqa: S606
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


def marked(mark: str) -> list[int]:
    """macOS: every process in the box whose profile allows the service name ``mark`` (nothing has
    that name: the rule itself is the mark). A box is inherited and cannot be left or replaced, so
    this finds a program wherever it went. Outside every box all names are allowed, in another box
    neither is."""
    count = _libc.proc_listallpids(None, 0)
    pids = (ctypes.c_int * (count + 256))()
    count = _libc.proc_listallpids(pids, ctypes.sizeof(pids))
    check = _libc.sandbox_check
    check.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int]  # the rest is variadic (arm64)
    by_service, quietly = 2, 0x40000000  # SANDBOX_FILTER_GLOBAL_NAME, SANDBOX_CHECK_NO_REPORT

    def allowed(pid: int, name: str) -> bool:
        service = ctypes.c_char_p(name.encode())
        return bool(check(pid, b"mach-lookup", by_service | quietly, service) == 0)

    return [
        pid
        for pid in pids[:count]
        if pid > 0 and not allowed(pid, "enzo.box.none") and allowed(pid, mark)
    ]


def _stop_all(first: int, mark: str) -> bool:
    """Stops everything the command started, and looks again until nothing is left. True then."""
    until = time.monotonic() + STOP_S
    while True:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(first, signal.SIGKILL)
        left = _family() if LINUX else marked(mark)
        for number in (signal.SIGSTOP, signal.SIGKILL):  # all frozen first: none can fork away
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
            return NOT_STARTED
        line += block
    if LINUX:
        _libc.prctl(_PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0)
    for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(number, signal.SIG_IGN)  # only the lifeline says when to stop
    ended, wake = os.pipe()
    os.set_blocking(wake, False)
    signal.signal(signal.SIGCHLD, lambda *_: None)
    signal.set_wakeup_fd(wake, warn_on_full_buffer=False)
    job = json.loads(line)
    # Held until the keeper ends, however it ends: a folder nobody holds has lost its keeper.
    lock = os.open(os.path.join(job["own"], "box.json"), os.O_RDONLY | os.O_CLOEXEC)
    fcntl.flock(lock, fcntl.LOCK_EX)
    first = _start(job)
    with open(os.path.join(job["own"], "first"), "w") as f:
        f.write(str(first))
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
    if _stop_all(first, job["mark"]):
        import shutil  # noqa: PLC0415 - slow to load, and the command is over by now

        shutil.rmtree(job["own"], ignore_errors=True)
    if code is None:
        return 128 + signal.SIGKILL
    return code if code >= 0 else 128 - code


if __name__ == "__main__":
    sys.exit(main())
