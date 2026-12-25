"""Trying a connector again by itself after it was out of reach (ADR 0119).

Enzo lists a connector's tools when it starts and on a check. Offline at that moment (a laptop
opened before its network is up, a service that is down) used to mean no tools until the person
pressed Check. Only "nobody answered" and "the server is in trouble" are tried again: never a
refusal, and a service that asked Enzo to slow down gets its pause first (§8.3)."""

import asyncio
import logging
from collections.abc import Awaitable, Callable

import httpx2

from enzo.connectors.mcp import (
    RATE_LIMIT_PAUSE_S,
    ConnectorError,
    HttpFailure,
    leaf,
    refusal,
    unreachable,
)

log = logging.getLogger("enzo.connectors.again")

#: How long to wait before each new try; the last one repeats.
WAITS_S: tuple[float, ...] = (30, 60, 120, 300, 900)

KEEPS_TRYING = "Enzo keeps trying by itself"


def why_not(label: str, exc: Exception) -> tuple[str, bool]:
    """Why a connector could not be listed, in Enzo's own words (the model reads them, unfenced:
    never the service's), and whether trying again may help."""
    found = leaf(exc)
    if isinstance(found, ConnectorError) and found.status is not None:
        return refusal(label, "connection", HttpFailure(found.status, "")), found.temporary
    if isinstance(found, ConnectorError):
        return str(found), found.temporary
    if away := unreachable(label, exc):
        return away, True
    return f"could not connect to {label} ({type(found).__name__})", False


def busy(exc: BaseException) -> bool:
    return getattr(leaf(exc), "status", None) == httpx2.codes.TOO_MANY_REQUESTS


class TryAgain:
    """One waiting try per connector, further apart each time, until it works or is stopped."""

    def __init__(self, run: Callable[[str], Awaitable[object]]) -> None:
        self._run = run
        self._waiting: dict[str, asyncio.Task[None]] = {}
        self._tries: dict[str, int] = {}

    def now(self, name: str) -> None:
        """Its tools changed at the service: list them again, once this step is over."""
        if name not in self._waiting:
            self._waiting[name] = asyncio.get_running_loop().create_task(self._after(name, 0))

    def later(self, name: str, *, busy: bool = False) -> None:
        tries = self._tries.get(name, 0)
        self._tries[name] = tries + 1
        wait = WAITS_S[min(tries, len(WAITS_S) - 1)]
        self.hold(name)
        self._waiting[name] = asyncio.get_running_loop().create_task(
            self._after(name, max(wait, RATE_LIMIT_PAUSE_S) if busy else wait)
        )

    async def _after(self, name: str, wait_s: float) -> None:
        await asyncio.sleep(wait_s)
        self._waiting.pop(name, None)  # from here on this try is the run, not a wait
        log.info("connector.trying_again", extra={"connector": name})
        try:
            await self._run(name)
        except Exception:  # nobody awaits this: say it, and let the next try decide
            log.exception("connector.try_failed", extra={"connector": name})
            self.later(name)

    def hold(self, name: str) -> None:
        """Drop the waiting try: one is running now."""
        task = self._waiting.pop(name, None)
        if task is not None:
            task.cancel()

    def stop(self, name: str) -> None:
        """It works, was refused, or is gone: nothing to try again."""
        self.hold(name)
        self._tries.pop(name, None)

    async def close(self) -> None:
        tasks = list(self._waiting.values())
        self._waiting.clear()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
