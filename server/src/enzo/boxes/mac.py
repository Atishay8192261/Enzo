"""The macOS box, as a Seatbelt profile for ``/usr/bin/sandbox-exec`` (ADR 0116).

Everything is refused unless a line below allows it. Paths are given as parameters-free quoted
strings, always resolved (``/private/tmp``, never ``/tmp``): Seatbelt compares real paths.
"""

from collections.abc import Sequence

_BASE = """\
(version 1)
(deny default)
(allow process-exec)
(allow process-fork)
(allow process-info* (target same-sandbox))
(allow signal (target same-sandbox))
(allow sysctl-read)
(allow file-read-metadata)
(allow file-ioctl (literal "/dev/dtracehelper") (literal "/dev/tty"))
(allow file-read* file-write-data
  (literal "/dev/null") (literal "/dev/zero") (literal "/dev/dtracehelper") (literal "/dev/tty"))
(allow file-read* (literal "/dev/random") (literal "/dev/urandom") (subpath "/dev/fd"))
(allow file-write-data (subpath "/dev/fd"))
(allow ipc-posix-sem)
(allow ipc-posix-shm-read* (ipc-posix-name "apple.shm.notification_center"))
(allow user-preference-read)
(allow mach-lookup
  (global-name "com.apple.system.opendirectoryd.libinfo")
  (global-name "com.apple.system.opendirectoryd.membership")
  (global-name "com.apple.system.logger")
  (global-name "com.apple.system.notification_center")
  (global-name "com.apple.logd")
  (global-name "com.apple.cfprefsd.daemon")
  (global-name "com.apple.cfprefsd.agent")
  (local-name "com.apple.cfprefsd.agent"))
"""
_NETWORK = """\
(allow network*)
(allow system-socket)
(allow mach-lookup
  (global-name "com.apple.SystemConfiguration.configd")
  (global-name "com.apple.SystemConfiguration.DNSConfiguration")
  (global-name "com.apple.dnssd.service")
  (global-name "com.apple.networkd")
  (global-name "com.apple.trustd")
  (global-name "com.apple.trustd.agent"))
(deny network-outbound (remote unix-socket))
(allow network-outbound (literal "/private/var/run/mDNSResponder"))
"""


def _quoted(path: str) -> str:
    return '"' + path.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _paths(rule: str, paths: Sequence[str]) -> str:
    return f"({rule} {' '.join(f'(subpath {_quoted(p)})' for p in paths)})\n" if paths else ""


def profile(
    *, hide: Sequence[str], read: Sequence[str], write: Sequence[str], never: Sequence[str],
    network: bool, mark: str,
) -> str:
    """The last matching line wins: everything readable, but not ``hide``, except ``read`` and
    ``write`` in it, and ``never`` in no case."""
    return "".join(
        [
            _BASE,
            "(allow file-read*)\n",
            _paths("deny file-read-data", hide),
            _paths("allow file-read*", [*read, *write]),
            _paths("allow file-write*", write),
            _paths("deny file-read-data file-write*", never),
            f"(deny file-read-data (literal {_quoted(mark)}))\n",
            _NETWORK if network else "",
        ]
    )
