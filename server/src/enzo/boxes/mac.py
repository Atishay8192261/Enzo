"""The macOS box, written for Seatbelt (``/usr/bin/sandbox-exec``, ADR 0118).

Everything is refused unless a line allows it, and the last line that fits decides. Files are
opened in three layers: all of the system, then nothing of the user's (``closed``), then what this
command needs (``read``, ``write``), and last what is never opened (``never``)."""

import os
import re
from collections.abc import Iterable
from pathlib import Path

from enzo.boxes.reach import HARMLESS, Reach

SANDBOX_EXEC = Path("/usr/bin/sandbox-exec")

_BASE = """\
(version 1)
(deny default)
(allow process-exec)
(allow process-fork)
(allow process-info*)
(allow signal (target same-sandbox))
(allow sysctl-read)
(allow pseudo-tty)
(allow ipc-posix-sem)
(allow ipc-posix-shm-read* (ipc-posix-name-prefix "apple."))
(allow ipc-posix-shm (ipc-posix-name-regex #"^/?(psm_|mp-|pym-)"))
(allow user-preference-read (preference-domain "kCFPreferencesAnyApplication"))
(allow file-read*)
(allow file-ioctl file-read* file-write-data
  (literal "/dev/null") (literal "/dev/zero") (literal "/dev/tty") (literal "/dev/ptmx")
  (literal "/dev/dtracehelper") (regex #"^/dev/ttys[0-9]+$") (subpath "/dev/fd"))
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
#: Names are looked up through mDNSResponder's socket; certificates are checked by trustd. This
#: computer's own ports are closed again unless the card said them.
_INTERNET = """\
(allow network*)
(allow system-socket)
(deny network-outbound (remote unix-socket))
(allow network-outbound (literal "/private/var/run/mDNSResponder"))
(allow mach-lookup
  (global-name "com.apple.SystemConfiguration.configd")
  (global-name "com.apple.SystemConfiguration.DNSConfiguration")
  (global-name "com.apple.dnssd.service")
  (global-name "com.apple.networkd")
  (global-name "com.apple.trustd")
  (global-name "com.apple.trustd.agent"))
"""
_NOT_LOCAL = '(deny network-outbound (remote ip "localhost:*"))\n'
_ONLY_LOCAL = """\
(allow system-socket)
(allow network-outbound (remote ip "localhost:*"))
(allow network-bind network-inbound (local ip "localhost:*"))
"""


#: ``confstr``'s name for the user's own temporary folder, which some programs use whatever
#: ``TMPDIR`` says. Only the names ``mktemp`` makes and Apple's compiler cache are opened in it.
_USER_TEMP = 65537


def _temporary() -> str:
    folder = os.path.realpath(os.confstr(_USER_TEMP) or "/private/tmp")
    names = rf"^{_plain(folder)}/(tmp\.[A-Za-z0-9]+|xcrun_db[^/]*)(/|$)"
    return f'(allow file-read-data file-read-xattr file-write* (regex #"{names}"))\n'


def _quoted(path: Path | str) -> str:
    text = str(path).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{text}"'


def _line(rule: str, paths: Iterable[Path], how: str = "subpath") -> str:
    under = " ".join(f"({how} {_quoted(p)})" for p in paths)
    return f"({rule} {under})\n" if under else ""


#: Named one by one: a rule for ``file-read-data`` wins over a later one for ``file-read*``.
_READ = "file-read-data file-read-xattr"


def _entries(rule: str, folders: Iterable[Path], names: str) -> str:
    """``rule`` for the entries with one of ``names``, at any depth of ``folders``."""
    under = " ".join(f'(regex #"^{_plain(f)}/(.*/)?({names})")' for f in folders)
    return f"({rule} {under})\n" if under else ""


def _plain(path: Path | str) -> str:
    """A path in a pattern. A quote would end the pattern: any character fits there instead."""
    return re.sub(r"([.^$*+?()\[\]{}|\\])", r"\\\1", str(path)).replace('"', ".")


def profile(reach: Reach, own: Path, mark: str, *, internet: bool, this_computer: bool) -> str:
    """``own``: the command's own folder, with ``tmp`` and the cleaned git settings in it.
    ``mark``: a service name nothing has; only this box allows it, so the keeper finds every
    process in it by asking the system."""
    tmp, settings = own / "tmp", own / "gitconfig"
    opened = [*reach.named, *reach.tools, *reach.hidden, reach.top, tmp]
    above = dict.fromkeys(folder for path in opened for folder in path.parents)
    all_ = f"{_READ} file-write*"
    network = _INTERNET if internet else _ONLY_LOCAL if this_computer else ""
    return "".join(
        [
            _BASE,
            _line(f"deny {_READ}", reach.closed),
            # The folders above may be listed, or no program could tell where it is (getcwd).
            _line(f"allow {_READ}", above, "literal"),
            _line(f"allow {all_}", reach.named),
            _entries(f"deny {all_}", reach.named, r"\.[^/]+"),
            _entries(f"allow {all_}", reach.named, "|".join(f"{_plain(n)}$" for n in HARMLESS)),
            _line(f"allow {_READ}", [*reach.tools, *reach.hidden]),
            _line(f"allow {all_}", [reach.top]),
            _line("deny file-write*", reach.fixed),
            _temporary(),
            _line(f"deny {all_}", reach.never),
            _line(f"allow {_READ}", [tmp, settings]),
            _line("allow file-write*", [tmp]),
            f"(allow mach-lookup (global-name {_quoted(mark)}))\n",
            network,
            _NOT_LOCAL if internet and not this_computer else "",
        ]
    )
