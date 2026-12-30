"""Someone who gave Enzo 0.4.1 a Tavily key, after the update that makes Enzo's own search the
default (ADR 0128): search works at once, Tavily hears nothing, and the key can be taken out."""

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


@pytest.mark.parametrize("chosen", [None, "tavily"])
async def test_a_tavily_key_from_before_is_not_used_and_can_be_taken_out(
    chosen: str | None, tmp_path: Path, database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault_key, saved = generate_key(), fake_key("tvly")
    before = CredentialStore(open_vault(tmp_path, vault_key), tmp_path / "connections.json")
    before.connect("tavily", ApiKeyCredential(api_key=SecretStr(saved)))
    monkeypatch.setenv("ENZO_VAULT_KEY", vault_key)
    monkeypatch.setenv("ENZO_CONFIG_DIR", str(tmp_path))
    if chosen:  # the way back
        monkeypatch.setenv("ENZO_SEARCH", chosen)
    web = Web(api_tavily_com={"results": []})
    monkeypatch.setattr(gateway, "public_client", lambda _s: web.client())

    app = gateway.create_app(Settings(env="test", database_url=database_url))
    async with (
        app.router.lifespan_context(app),
        httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url="http://enzo") as c,
    ):

        async def tavily() -> dict[str, object]:
            rows = (await c.get("/connections")).json()
            return next((r for r in rows if r["provider"] == "tavily"), {"connected": False})

        call = ToolCall(id="1", name="web_search", arguments_json='{"query": "PostgreSQL"}')
        found = await app.state.service.registry.execute(call)
        assert found.status == "ok"
        assert "api.tavily.com" in web.hosts() if chosen else "api.tavily.com" not in web.hosts()
        assert ("https://www.postgresql.org" in found.result.content) == (chosen is None)
        assert not any(saved in str(r.headers) for r in web.asked if r.url.host != "api.tavily.com")

        row = await tavily()
        assert (row["connected"], row["method"]) == (True, "api_key")
        assert row["purpose"] == "no longer used: Enzo searches the web itself"
        (await c.delete("/connections/tavily")).raise_for_status()
        assert (await tavily())["connected"] is False
        again = await app.state.service.registry.execute(call)
        assert again.status == "ok"
