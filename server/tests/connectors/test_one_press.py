"""Connect for a service Enzo offers is one press: signing in adds it (ADR 0120)."""

import json
from pathlib import Path

import pytest

from enzo.connectors import known, limits
from enzo.gateway import custom_connectors
from enzo.store.repository import Store
from tests.connectors.test_connector_life import Service, ask
from tests.connectors.test_custom import app_with, connectors
from tests.connectors.test_sign_in import body, consent, held
from tests.gateway.test_api import service

POPULAR = Path(__file__).parents[3] / "clients/chat/src/popular.json"


def test_the_gateway_and_the_apps_offer_the_same_services() -> None:
    offered = {p["url"] for p in json.loads(POPULAR.read_text()) if not p.get("hidden")}
    assert offered == known.KNOWN


async def test_signing_in_adds_a_service_enzo_offers(
    store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    there, custom = Service(), connectors(tmp_path)
    async with there.up() as url, app_with(service(store, {}), custom) as c:
        monkeypatch.setattr(custom_connectors, "KNOWN", frozenset({url}))
        started = (await c.post("/connectors/sign-in", json={**body(url), "add": True})).json()
        page = await consent(c, started)  # the app may be closed by now: nothing waits for it
        assert "Notes is connected" in page.text
        (listed,) = (await c.get("/connectors")).json()
        assert (listed["name"], listed["state"], listed["sign_in"]) == ("notes", "working", True)
        assert await ask(custom) == "pasta: Buy basil."
        assert "tokens" in held(custom)
        done = (await c.get(f"/connectors/sign-in/{started['login_id']}")).json()
        assert done["status"] == "connected"
        assert done["added"] == listed
        assert done["preview"] is None

        # Exactly as after "Add": what it marked as only reading runs, everything else asks.
        asks = {t["name"]: t["changes"] for t in listed["tools"]}
        assert (asks["search_notes"], asks["add_note"]) == (False, True)
        registry = custom._registry
        assert {t.name: t.requires_approval for t in registry.all() if t.group == "notes"} == {
            f"notes_{name}": changes for name, changes in asks.items()
        }
        # Too late to cancel: it says so, and stays.
        late = (await c.delete(f"/connectors/sign-in/{started['login_id']}")).json()
        assert (late["status"], late["added"]) == ("connected", listed)
        assert len((await c.get("/connectors")).json()) == 1


async def test_any_other_address_still_shows_its_tools_first(store: Store, tmp_path: Path) -> None:
    """Asking for it to be added is not enough: the gateway goes by its own list."""
    there, custom = Service(), connectors(tmp_path)
    async with there.up() as url, app_with(service(store, {}), custom) as c:
        started = (await c.post("/connectors/sign-in", json={**body(url), "add": True})).json()
        page = await consent(c, started)
        assert "Go back to Enzo to add it" in page.text  # not "is connected": it isn't yet
        done = (await c.get(f"/connectors/sign-in/{started['login_id']}")).json()
        assert done["added"] is None
        assert "add_note" in {t["name"] for t in done["preview"]["tools"]}
        assert (await c.get("/connectors")).json() == []


async def test_a_service_that_only_reads_says_so_and_a_taken_name_leaves_nothing(
    store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    there, custom = Service(), connectors(tmp_path)
    async with there.up() as url, app_with(service(store, {}), custom) as c:
        monkeypatch.setattr(custom_connectors, "KNOWN", frozenset({url}))
        only = limits.Limit(allow=frozenset({"search_notes"}), note="Enzo can only read here.")
        monkeypatch.setattr(custom_connectors, "limit_for", lambda _url: only)
        two = [
            (await c.post("/connectors/sign-in", json={**body(url), "add": True})).json()
            for _ in range(2)
        ]
        await consent(c, two[0])
        first = (await c.get(f"/connectors/sign-in/{two[0]['login_id']}")).json()
        assert first["message"] == "Enzo can only read here."
        before = held(custom)
        second = await consent(c, two[1])  # the other window
        assert second.status_code == 400
        assert "notes" in second.text
        assert held(custom) == before
        assert await ask(custom) == "pasta: Buy basil."
