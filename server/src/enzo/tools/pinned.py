"""Reads of outside pages connect only to the addresses that were checked (ADR 0011, finding M2).

``check_public`` looks the host up before a fetch and refuses one inside a private network. The
HTTP client then looks the name up again to connect, and a name can answer differently the second
time: a public address for the check, 127.0.0.1 or the cloud's metadata address for the connect
(DNS rebinding). So the client used for outside pages connects through ``PinnedBackend``: it looks
the name up once, refuses it if any address is private, and connects to an address it just
checked. TLS still names the host (httpcore sends the request's host as SNI and checks the
certificate against it), so only the address is pinned.

A private address the user named themselves (a watch on a page on this computer, approved on its
card) is let through for that one fetch with ``allow_private``.

With a proxy set in the environment the proxy looks names up, so this check cannot be made here;
``public_client`` then keeps the proxy and ``check_public``'s limit stands (ADR 0011).
"""

import asyncio
import contextlib
import contextvars
import ipaddress
import socket
import urllib.request
from collections.abc import Iterable, Iterator
from typing import Any

import httpcore2
import httpx2

type IP = ipaddress.IPv4Address | ipaddress.IPv6Address

#: Words of the error a refused connect raises; ``fetch_body`` looks for them.
REFUSED = "points inside a private network"

#: Hosts whose private addresses this fetch may reach (lower case).
_allowed: contextvars.ContextVar[frozenset[str]] = contextvars.ContextVar(
    "enzo_private_ok", default=frozenset()
)


@contextlib.contextmanager
def allow_private(host: str) -> Iterator[None]:
    """Inside this block, connects to ``host`` may reach a private address."""
    token = _allowed.set(_allowed.get() | {host.lower().strip("[]")})
    try:
        yield
    finally:
        _allowed.reset(token)


async def addresses(host: str, port: int) -> list[IP]:
    """Every address of ``host``, in the order the system gives them; [] when none."""
    try:
        return [ipaddress.ip_address(host.strip("[]"))]
    except ValueError:
        pass
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror:
        return []
    found: list[IP] = []
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip not in found:
            found.append(ip)
    return found


class PinnedBackend(httpcore2.AsyncNetworkBackend):
    """Connects only to an address it checked a moment before (see the module's docstring)."""

    def __init__(self, inner: httpcore2.AsyncNetworkBackend | None = None) -> None:
        self._inner = inner or httpcore2.AnyIOBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,  # noqa: ASYNC109 - httpcore's own signature
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore2.AsyncNetworkStream:
        found = await addresses(host, port)
        if not found:
            msg = f"could not find the address of {host}"
            raise httpcore2.ConnectError(msg)
        private = sorted(str(a) for a in found if not a.is_global)
        if private and host.lower().strip("[]") not in _allowed.get():
            msg = f"{host} {REFUSED} ({', '.join(private)}); Enzo does not read those"
            raise httpcore2.ConnectError(msg)
        last: Exception = httpcore2.ConnectError(f"could not connect to {host}")
        for ip in found:
            try:
                return await self._inner.connect_tcp(
                    str(ip),
                    port,
                    timeout=timeout,
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except (httpcore2.ConnectError, httpcore2.ConnectTimeout) as exc:
                last = exc
        raise last

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,  # noqa: ASYNC109 - httpcore's own signature
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore2.AsyncNetworkStream:
        msg = "outside pages are never read through a local socket"
        raise httpcore2.ConnectError(msg)

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


class PinnedTransport(httpx2.AsyncHTTPTransport):
    """httpx's own transport, connecting through ``PinnedBackend``."""

    def __init__(self, backend: httpcore2.AsyncNetworkBackend | None = None) -> None:
        super().__init__()
        # The pool takes its backend only when made; httpx makes it with the default one.
        pool = self._pool
        if not isinstance(pool, httpcore2.AsyncConnectionPool):
            msg = "httpx made no connection pool; outside pages cannot be read safely"
            raise TypeError(msg)
        pool._network_backend = PinnedBackend(backend)


def proxied() -> bool:
    """Whether the environment sends requests through a proxy (which then looks names up)."""
    proxies = urllib.request.getproxies()
    return bool(proxies.get("https") or proxies.get("http"))


def public_client(timeout: float = 20.0) -> httpx2.AsyncClient:
    """The client for outside pages: no automatic redirects (every hop is checked), and
    connects pinned to checked addresses unless a proxy looks names up (module docstring)."""
    if proxied():
        return httpx2.AsyncClient(timeout=httpx2.Timeout(timeout), follow_redirects=False)
    return httpx2.AsyncClient(
        transport=PinnedTransport(), timeout=httpx2.Timeout(timeout), follow_redirects=False
    )
