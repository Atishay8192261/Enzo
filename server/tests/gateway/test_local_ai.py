"""Settings' switch for a company's AI helping a local one (ADR 0139)."""

from pathlib import Path

import httpx2

from enzo.agent.service import ConversationService
from enzo.brain.companies import Companies
from enzo.brain.config import load_config
from enzo.brain.router import Router
from enzo.config import Settings
from enzo.gateway.app import create_app
from enzo.store.repository import Store
from tests.agent import tools as t


async def test_the_switch_shows_the_answer_and_changes_it(store: Store, tmp_path: Path) -> None:
    router = Router(load_config(), companies=Companies(tmp_path))
    service = ConversationService(store, router, t.registry())
    app = create_app(Settings(env="test"), service=service)
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://enzo") as c:
        assert (await c.get("/local-ai")).json() == {"used": False, "companies": None}
        for said in (True, False):
            put = await c.put("/local-ai", json={"companies": said})
            assert put.json()["companies"] is said
            assert Companies(tmp_path).read() is said
        assert (await c.put("/local-ai", json={"companies": "yes?"})).status_code == 422
