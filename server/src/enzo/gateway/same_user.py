"""Sign-in pages answer only the user's own programs (security review M11).

Opening a link in the browser puts it on a command line (``xdg-open URL``, then the browser's
own), and on Linux every user of the computer can read command lines. Those links carry a
one-time web code (``/auth/web?code=…``) or a sign-in attempt (``/auth/google/<id>``), and the
providers send the browser back to ``/auth/…/callback``. Another user who copied one could sign
their own browser in to this Enzo, or finish a sign-in with their own Google account so that
Enzo reads their mail as the user's.

So on Linux, a request to ``/auth/…`` that comes over loopback must come from a socket of the
user the gateway runs as. The kernel says who owns each TCP socket in ``/proc/net/tcp`` (the way
``identd`` answers). Requests from other computers (the always-on machine's own network) and
other systems are left as they were: there the link was never on this computer's command lines.
"""

import ipaddress
import logging
import os
import sys
from collections.abc import Callable
from pathlib import Path

from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

log = logging.getLogger("enzo.gateway")

type Address = tuple[str, int]
#: The owner (uid) of the TCP socket at ``local`` connected to ``remote``; None: not found.
type Owner = Callable[[Address, Address], int | None]

PROC_NET = Path("/proc/net")
REFUSED = (
    "This sign-in link was opened by another user of this computer, so Enzo refused it. "
    "Open it from your own account."
)


def _address(field: str) -> Address | None:
    """``0100007F:1F90`` (IPv4) or the 32-digit IPv6 form, as the kernel writes them."""
    try:
        hex_host, hex_port = field.split(":")
        port = int(hex_port, 16)
        raw = bytes.fromhex(hex_host)
    except ValueError:
        return None
    if len(raw) not in (4, 16):
        return None
    # Each 32-bit word is in the computer's own byte order (little-endian on every Linux Enzo
    # runs on).
    words = b"".join(raw[i : i + 4][::-1] for i in range(0, len(raw), 4))
    return _host(ipaddress.ip_address(words)), port


def _host(host: ipaddress.IPv4Address | ipaddress.IPv6Address) -> str:
    """One spelling per address: ``::ffff:127.0.0.1`` (a dual-stack socket) is ``127.0.0.1``."""
    if isinstance(host, ipaddress.IPv6Address) and host.ipv4_mapped is not None:
        return str(host.ipv4_mapped)
    return str(host)


def socket_owner(local: Address, remote: Address, proc: Path = PROC_NET) -> int | None:
    """The uid that owns the TCP socket at ``local`` connected to ``remote``, from the kernel."""
    try:
        want = (
            (_host(ipaddress.ip_address(local[0])), local[1]),
            (_host(ipaddress.ip_address(remote[0])), remote[1]),
        )
    except ValueError:
        return None
    for table in ("tcp", "tcp6"):
        try:
            lines = (proc / table).read_text(encoding="ascii", errors="replace").splitlines()[1:]
        except OSError:
            continue
        for line in lines:
            fields = line.split()
            if len(fields) < 8:
                continue
            if (_address(fields[1]), _address(fields[2])) == want:
                try:
                    return int(fields[7])
                except ValueError:
                    return None
    return None


def _loopback(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class SameUserSignIns:
    def __init__(
        self,
        app: ASGIApp,
        owner: Owner = socket_owner,
        me: int | None = None,
        linux: bool = sys.platform.startswith("linux"),
    ) -> None:
        self.app = app
        self._owner = owner
        self._me = os.getuid() if me is None else me
        self._linux = linux

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and self._other_user(scope):
            log.warning("auth.other_user", extra={"path": scope.get("path", "")})
            await PlainTextResponse(REFUSED, status_code=403)(scope, receive, send)
            return
        await self.app(scope, receive, send)

    def _other_user(self, scope: Scope) -> bool:
        path = scope.get("path", "")
        if not self._linux or not (path == "/auth" or path.startswith("/auth/")):
            return False
        client, server = scope.get("client"), scope.get("server")
        if not client or not server or not _loopback(client[0]):
            return False
        # The browser's socket: its end is the client's address, connected to the gateway.
        owner = self._owner((client[0], client[1]), (server[0], server[1]))
        # Not found (a test transport, a socket already closed): nothing shows another user.
        # Root is let through: it can read the gateway token anyway, and a proxy run as root
        # (``tailscale serve``) is how some reach their own Enzo.
        return owner is not None and owner not in (self._me, 0)
