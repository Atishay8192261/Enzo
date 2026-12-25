"""Closing the gateway ends, also when a part of it never answers (ADR 0116)."""

import asyncio
import logging

import pytest

from enzo.gateway import app


async def test_a_part_that_hangs_or_breaks_does_not_keep_the_rest_open(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(app, "CLOSE_S", 0.05)
    closed: list[str] = []

    async def hangs() -> None:
        await asyncio.Event().wait()

    async def breaks() -> None:
        msg = "no database"
        raise OSError(msg)

    async def last() -> None:
        await asyncio.sleep(0)  # past the limit, a part that needs a moment still gets it
        closed.append("last")

    async with asyncio.timeout(3):
        await app._close(hangs, breaks, hangs, last)
    assert closed == ["last"]
    cut = [r for r in caplog.records if r.message == "gateway.close_cut"]
    assert len(cut) == 2
    assert cut[0].levelno == logging.ERROR
    assert "hangs" in cut[0].__dict__["part"]
