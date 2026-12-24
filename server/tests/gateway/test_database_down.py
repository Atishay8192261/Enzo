"""While Enzo's own database is down, the apps are told so in plain words (ADR 0016)."""

from types import SimpleNamespace

import httpx2
import pytest

from enzo.config import Settings
from enzo.gateway.app import create_app
from enzo.store.repository import Store


async def _ask(url: str, problem: str | None) -> httpx2.Response:
    dead = url.rsplit("@", 1)[0] + "@127.0.0.1:1/enzo"  # nothing listens there
    store = Store.from_url(dead)
    app = create_app(Settings(database_url=dead), service=SimpleNamespace(store=store))  # type: ignore[arg-type]
    app.state.database = SimpleNamespace(problem=problem)
    try:
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url="http://127.0.0.1"
        ) as client:
            return await client.get("/conversations")
    finally:
        await store.close()


async def test_a_dead_database_is_said_in_plain_words(database_url: str) -> None:
    answer = await _ask(database_url, "Enzo's database stopped and is starting again.")
    assert answer.status_code == 503
    assert answer.json() == {"detail": "Enzo's database stopped and is starting again."}


async def test_any_other_failure_is_not_blamed_on_it(database_url: str) -> None:
    with pytest.raises(OSError, match="Connect call failed"):
        await _ask(database_url, None)
