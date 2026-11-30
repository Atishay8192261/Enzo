"""Ending a sign-in at the provider (OAuth token revocation), reported exactly as it went (#47).

OpenAI ("Accounts and sessions", developers.openai.com/siwc, read 2026-11-30): POST the refresh
token to the ``revocation_endpoint``; an empty 200 is success, also for a token that was already
invalid. On a network failure or a 5xx, retry with backoff; if it is still not confirmed, clear the
tokens anyway and tell the user that remote revocation was not confirmed.

Google ("OAuth 2.0 for iOS & Desktop Apps", token revocation, read 2026-11-30): POST the token to
``https://oauth2.googleapis.com/revoke``; 200 is success, 400 carries an error code, and
``invalid_token`` means the token no longer works (already revoked or expired).
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal

import httpx2

#: How long one revocation request may take, and all of them together: the user is waiting.
REQUEST_TIMEOUT = httpx2.Timeout(6.0, connect=3.0)
DEADLINE_S = 20.0
#: Waits between tries after a network failure or a 5xx (three tries in all).
BACKOFF_S = (0.5, 1.5)

type Outcome = Literal["confirmed", "already_ended", "not_confirmed"]
type Failure = Literal["unavailable", "refused"]


@dataclass(frozen=True, slots=True)
class Revocation:
    """What the provider said when Enzo ended a sign-in there."""

    #: "confirmed": the provider ended it. "already_ended": the provider said the token no longer
    #: worked. "not_confirmed": Enzo could not get a yes (the tokens are forgotten here anyway).
    outcome: Outcome
    #: Why it is not confirmed: "unavailable" (no answer, or a server error, after retries),
    #: "refused" (the provider said no); None when Enzo had no way to ask.
    failure: Failure | None = None


async def revoke(
    send: Callable[[], Awaitable[httpx2.Response | None]],
    *,
    log: logging.Logger,
    what: str,
    already_ended: Callable[[httpx2.Response], bool] = lambda _response: False,
) -> Revocation:
    """Ask the provider to end a sign-in, retrying only what may pass on a second try. ``send``
    makes one request, or returns None when there is no way to ask. One log line says how it
    went: never the token, only the outcome, the last status and the number of tries."""
    tries = 0
    status: int | None = None
    result = Revocation("not_confirmed", "unavailable")
    try:
        async with asyncio.timeout(DEADLINE_S):
            for wait in (*BACKOFF_S, None):
                tries += 1
                try:
                    response = await send()
                except httpx2.HTTPError:
                    status = None
                else:
                    if response is None:
                        result = Revocation("not_confirmed")
                        break
                    status = response.status_code
                    if response.is_success:  # the docs say 200; any 2xx is a yes
                        result = Revocation("confirmed")
                        break
                    if already_ended(response):
                        result = Revocation("already_ended")
                        break
                    if status < httpx2.codes.INTERNAL_SERVER_ERROR:
                        result = Revocation("not_confirmed", "refused")
                        break
                if wait is not None:
                    await asyncio.sleep(wait)
    except TimeoutError:
        result = Revocation("not_confirmed", "unavailable")
    log.info(
        "%s sign-out",
        what,
        extra={
            "remote_sign_out": result.outcome,
            "failure": result.failure,
            "status": status,
            "tries": tries,
        },
    )
    return result
