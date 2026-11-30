"""Ending a sign-in at the provider: retries, the deadline, and nothing claimed without a yes."""

import asyncio
import logging
import time

import httpx2
import pytest

from enzo.accounts.revoke import Revocation, revoke

log = logging.getLogger("enzo.accounts.test")


async def test_a_provider_that_never_answers_is_given_up_on_in_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("enzo.accounts.revoke.DEADLINE_S", 0.05)

    async def hangs() -> httpx2.Response:
        await asyncio.sleep(30)
        return httpx2.Response(200)

    started = time.monotonic()
    assert await revoke(hangs, log=log, what="test") == Revocation("not_confirmed", "unavailable")
    assert time.monotonic() - started < 1  # the user is waiting on the sign-out


async def test_no_way_to_ask_claims_nothing_and_asks_once() -> None:
    tries = 0

    async def nowhere() -> None:
        nonlocal tries
        tries += 1

    assert await revoke(nowhere, log=log, what="test") == Revocation("not_confirmed")
    assert tries == 1


async def test_only_a_success_is_a_yes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("enzo.accounts.revoke.BACKOFF_S", (0.0, 0.0))
    for status, expected in [
        (204, Revocation("confirmed")),
        (302, Revocation("not_confirmed", "refused")),  # a redirect is not a yes
        (400, Revocation("not_confirmed", "refused")),
        (500, Revocation("not_confirmed", "unavailable")),
    ]:

        async def answer(status: int = status) -> httpx2.Response:
            return httpx2.Response(status)

        assert await revoke(answer, log=log, what="test") == expected
