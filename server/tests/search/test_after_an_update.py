"""Someone who gave Enzo 0.4.1 a key for Tavily, the search service it used then: after the update
Enzo starts, searches by itself, and keeps nothing of that account (ADR 0128)."""

import json
from pathlib import Path

import httpx2
import pytest
from pydantic import SecretStr

from enzo.accounts.store import ApiKeyCredential, CredentialStore
from enzo.accounts.vault import generate_key, open_vault
from enzo.brain import ToolCall
from enzo.config import Settings
from enzo.gateway import app as gateway
from tests.fakes import fake_key
from tests.search.answers import Web


async def test_a_search_key_from_before_the_update_is_gone_and_nothing_breaks(
    tmp_path: Path, database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault_key, saved = generate_key(), fake_key("tvly")
    index = tmp_path / "connections.json"
    before = CredentialStore(open_vault(tmp_path, vault_key), index)
    before.connect("tavily", ApiKeyCredential(api_key=SecretStr(saved)))
    before.connect("xai", ApiKeyCredential(api_key=SecretStr(fake_key("xai"))))
    monkeypatch.setenv("ENZO_VAULT_KEY", vault_key)
    monkeypatch.setenv("ENZO_CONFIG_DIR", str(tmp_path))
    web = Web()
    monkeypatch.setattr(gateway, "public_client", lambda _s: web.client())

    app = gateway.create_app(Settings(env="test", database_url=database_url))
    async with (
        app.router.lifespan_context(app),
        httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url="http://enzo") as c,
    ):
        rows = {r["provider"]: r["connected"] for r in (await c.get("/connections")).json()}
        assert "tavily" not in rows
        assert rows["xai"] is True  # the other accounts stay
        call = ToolCall(id="1", name="web_search", arguments_json='{"query": "PostgreSQL"}')
        found = await app.state.service.registry.execute(call)
    assert found.status == "ok"
    assert "https://www.postgresql.org" in found.result.content
    assert not any("tavily" in host for host in web.hosts())
    assert list(json.loads(index.read_text())) == ["xai"]
    assert CredentialStore(open_vault(tmp_path, vault_key), index).api_key("tavily") is None
