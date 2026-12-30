"""A full disk is said in plain words, never as SQL."""

import errno
from collections.abc import Callable

import httpx2
import pytest
from asyncpg.exceptions import DiskFullError, UniqueViolationError
from fastapi import FastAPI
from sqlalchemy.exc import DBAPIError

from enzo import disk
from enzo.gateway.app import create_app


def wrapped(cause: BaseException) -> DBAPIError:
    """As SQLAlchemy hands it on: the driver's error in ``orig``, with Postgres' code."""
    return DBAPIError("INSERT INTO messages …", {}, cause)


@pytest.mark.parametrize(
    ("exc", "full"),
    [
        (wrapped(DiskFullError("could not extend file")), True),
        (OSError(errno.ENOSPC, "No space left on device"), True),
        (wrapped(UniqueViolationError("duplicate key")), False),
        (OSError(errno.EACCES, "Permission denied"), False),
        (ValueError("disk full"), False),
    ],
)
def test_what_counts_as_a_full_disk(exc: BaseException, full: bool) -> None:
    assert disk.is_full(exc) is full
    outer = RuntimeError("the turn failed")
    outer.__cause__ = exc
    assert disk.is_full(outer) is full


async def test_the_apps_are_told_in_plain_words() -> None:
    app: FastAPI = create_app()

    def refuse() -> None:
        raise wrapped(DiskFullError("could not extend file"))

    route: Callable[..., None] = refuse
    app.add_api_route("/refuse", route)
    app.router.routes.insert(0, app.router.routes.pop())
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url="http://127.0.0.1"
    ) as client:
        answer = await client.get("/refuse")
    assert (answer.status_code, answer.json()) == (507, {"detail": disk.FULL})
