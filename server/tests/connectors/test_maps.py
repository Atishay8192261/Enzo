"""Google Maps (ADR 0080): Google's own tool schemas with the Pro options taken out, results that
are never kept, the key check, and tools following the account."""

import asyncio
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx2
import pytest

from enzo.accounts.service import AccountsService
from enzo.agent.service import ConversationService
from enzo.brain import (
    AuthError,
    ProviderConnectionError,
    ProviderServerError,
    RateLimitError,
    ToolCall,
)
from enzo.brain.config import load_config
from enzo.brain.router import Router
from enzo.config import Settings
from enzo.connectors.maps import (
    CONSOLE,
    KEY_HEADER,
    LABEL,
    MOST_STOPS,
    RESOLVE_URL,
    check_maps_key,
    maps_tools,
)
from enzo.connectors.mcp import ConnectorError
from enzo.gateway.app import Connectors, create_app
from enzo.gateway.connections import SERVICES
from enzo.store.repository import Store
from enzo.tools import ToolRegistry
from enzo.tools.registry import JsonArgs
from enzo.tools.unstored import Source, sources
from tests.accounts.vaults import file_store
from tests.brain.test_anthropic_brain import brain as claude_brain
from tests.brain.test_anthropic_brain import streaming, wire_message
from tests.connectors.fake_maps import PLACE, client_for, fake_maps
from tests.fakes import fake_key
from tests.gateway.test_api import client, new_conversation
from tests.gateway.test_api import config as gateway_config

KEY = fake_key("maps")


async def _tools(state_bad_key: bool = False) -> tuple[list[Any], Any]:
    server, state = fake_maps()
    state.bad_key = state_bad_key
    return await maps_tools(lambda: KEY, connect=lambda: client_for(server)), state


async def test_five_read_tools_without_what_google_bills_as_pro() -> None:
    assert await maps_tools(lambda: None) == []  # not connected: no tools
    tools, _ = await _tools()
    by_name = {t.name: t for t in tools}
    assert sorted(by_name) == [
        "maps_compute_routes",
        "maps_lookup_weather",
        "maps_resolve_maps_urls",
        "maps_resolve_names",
        "maps_search_places",
    ]  # search_along_route is Pro on every call
    places = by_name["maps_search_places"].schema["properties"]
    assert "includeExtendedDetails" not in places
    assert "pageSize" not in places
    routes = by_name["maps_compute_routes"].schema["properties"]
    assert "routingPreference" not in routes
    assert routes["intermediateWaypoints"]["maxItems"] == MOST_STOPS
    weather = by_name["maps_lookup_weather"].schema["properties"]["capabilities"]
    assert weather["items"]["enum"] == ["WEATHER", "AIR_QUALITY"]  # no pollen
    for t in tools:
        assert t.unstored == LABEL
        assert t.keep_whole  # never written to a stored text either
        assert not t.requires_approval
        assert t.untrusted_output


async def test_a_pro_option_from_the_brain_never_reaches_google() -> None:
    tools, state = await _tools()
    registry = ToolRegistry(tools)
    asked = {"textQuery": "coffee", "pageSize": 20}
    call = ToolCall(id="c1", name="maps_search_places", arguments_json=json.dumps(asked))
    outcome = await registry.execute(call)
    assert outcome.result.is_error
    assert state.calls == []


async def test_a_place_search_names_its_source() -> None:
    tools, state = await _tools()
    registry = ToolRegistry(tools)
    call = ToolCall(id="c1", name="maps_search_places", arguments_json='{"textQuery": "coffee"}')
    outcome = await registry.execute(call)
    assert not outcome.result.is_error
    assert state.calls == [("search_places", {"textQuery": "coffee"})]
    assert sources(outcome.result, LABEL) == [
        Source(service=LABEL, title=PLACE["attribution"]["title"], url=PLACE["attribution"]["url"])  # type: ignore[index]
    ]


async def test_a_key_google_rejects_stops_maps_until_it_is_replaced() -> None:
    tools, state = await _tools(state_bad_key=True)
    search = next(t for t in tools if t.name == "maps_resolve_names")
    with pytest.raises(ConnectorError) as raised:
        await search.handler(JsonArgs(queries=[{"text": "Eiffel Tower"}]))
    assert raised.value.stop == "auth"
    assert "API key not valid" in str(raised.value)
    with pytest.raises(ConnectorError, match="/login maps"):
        await search.handler(JsonArgs(queries=[{"text": "Louvre"}]))
    assert len(state.calls) == 1  # never asked again with a key Google refused


@pytest.mark.parametrize(
    ("status", "body", "error", "words"),
    [
        (200, {"results": []}, None, ""),
        (
            400,
            {"error": {"status": "INVALID_ARGUMENT", "details": "API_KEY_INVALID"}},
            AuthError,
            "copy it again",
        ),
        (400, {"error": {"status": "INVALID_ARGUMENT"}}, ProviderServerError, "HTTP 400"),
        (403, {"error": {"status": "PERMISSION_DENIED"}}, AuthError, CONSOLE),
        (429, {}, RateLimitError, "rate limiting"),
        (500, {}, ProviderServerError, "HTTP 500"),
    ],
)
async def test_the_key_check_says_what_google_said(
    status: int, body: dict[str, Any], error: type[Exception] | None, words: str
) -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(status, json=body)

    async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as http:
        if error is None:
            await check_maps_key(KEY, http_client=http)
        else:
            with pytest.raises(error, match=words):
                await check_maps_key(KEY, http_client=http)
    assert str(seen[0].url) == RESOLVE_URL
    assert seen[0].headers[KEY_HEADER] == KEY


async def test_the_key_check_says_when_google_cannot_be_reached() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("no route", request=request)

    async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as http:
        with pytest.raises(ProviderConnectionError):
            await check_maps_key(KEY, http_client=http)


async def test_connect_and_check_say_what_to_turn_on(tmp_path: Path) -> None:
    """A key whose project lacks the Maps API: the user is told what to turn on and where, both
    when connecting it and when checking it later (not only "maps rejected this key")."""
    answer = {"status": 403}

    def handler(_request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(answer["status"], json={"error": {"status": "PERMISSION_DENIED"}})

    async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as google:

        async def check(key: str) -> None:
            await check_maps_key(key, http_client=google)

        async def check_key(_cfg: Any, _key: str) -> None:
            return None

        services = {"maps": replace(SERVICES["maps"], check=check)}
        accounts = AccountsService(
            load_config(), file_store(tmp_path), check_key, services=services
        )
        app = create_app(Settings(env="test"), accounts=accounts)
        transport = httpx2.ASGITransport(app=app)
        async with httpx2.AsyncClient(transport=transport, base_url="http://enzo") as c:
            r = await c.put("/connections/maps", json={"api_key": KEY})
            assert r.status_code == 422
            assert CONSOLE in r.json()["detail"]
            assert KEY not in r.text
            answer["status"] = 200
            assert (await c.put("/connections/maps", json={"api_key": KEY})).status_code == 200
            answer["status"] = 403
            r = await c.post("/connections/maps/check")
            assert r.json()["ok"] is False
            assert CONSOLE in r.json()["detail"]


async def test_maps_tools_follow_the_account(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server, _ = fake_maps()

    async def check(_key: str) -> None:
        return None

    async def check_key(_cfg: Any, _key: str) -> None:
        return None

    services = {"maps": replace(SERVICES["maps"], check=check)}
    accounts = AccountsService(load_config(), file_store(tmp_path), check_key, services=services)
    registry = ToolRegistry()

    async def tools_with_fake(key: Any) -> list[Any]:
        return await maps_tools(key, connect=lambda: client_for(server))

    monkeypatch.setattr("enzo.gateway.app.maps_tools", tools_with_fake)
    async with httpx2.AsyncClient() as http:
        hub = Connectors(registry, accounts, http)
        await hub.refresh("maps")
        assert registry.get("maps_search_places") is None
        await accounts.connect_api_key("maps", KEY)
        await hub.refresh("maps")
        assert registry.get("maps_search_places") is not None
        accounts.disconnect("maps")
        await hub.refresh("maps")
        assert registry.get("maps_search_places") is None
        await hub.close()


async def test_a_slow_listing_never_brings_back_a_disconnected_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Listing Maps' tools for a key is still waiting on Google when the user disconnects: the
    disconnect's refresh decides, and the late listing installs nothing."""
    server, _ = fake_maps()
    release = asyncio.Event()

    async def check(_key: str) -> None:
        return None

    async def check_key(_cfg: Any, _key: str) -> None:
        return None

    services = {"maps": replace(SERVICES["maps"], check=check)}
    accounts = AccountsService(load_config(), file_store(tmp_path), check_key, services=services)
    await accounts.connect_api_key("maps", KEY)
    registry = ToolRegistry()

    async def slow_tools(key: Any) -> list[Any]:
        tools = await maps_tools(key, connect=lambda: client_for(server))
        if tools:
            await release.wait()  # Google is slow to answer this one
        return tools

    monkeypatch.setattr("enzo.gateway.app.maps_tools", slow_tools)
    async with httpx2.AsyncClient() as http:
        hub = Connectors(registry, accounts, http)
        slow = asyncio.create_task(hub.refresh("maps"))
        await asyncio.sleep(0.2)
        accounts.disconnect("maps")
        await hub.refresh("maps")
        release.set()
        await slow
        assert registry.get("maps_search_places") is None
        await hub.close()


async def test_a_turn_holding_a_maps_result_never_reaches_claudes_prompt_cache(
    store: Store,
) -> None:
    """Atishay, 2026-12-16 (ADR 0080 #9): Claude caches a request only while it holds no whole
    Maps result. The bodies here are what the Claude SDK really sends."""
    tools, _ = await _tools()
    replies = iter(
        [
            wire_message(
                [
                    {
                        "type": "tool_use",
                        "id": "toolu_1",
                        "name": "maps_search_places",
                        "input": {"textQuery": "coffee"},
                    }
                ],
                stop_reason="tool_use",
            ),
            wire_message([{"type": "text", "text": "Blue Bottle Coffee."}]),
            wire_message([{"type": "text", "text": "You're welcome."}]),
        ]
    )
    sent: list[dict[str, Any]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        return streaming(next(replies), sent)(request)

    claude = claude_brain(handler)
    router = Router(gateway_config(), build=lambda _c: claude, available=lambda _c: True)
    svc = ConversationService(store, router, ToolRegistry(tools))
    async with client(svc) as c:
        cid = await new_conversation(c)
        await c.post(f"/conversations/{cid}/turns", json={"message": "coffee near me?"})
        await c.post(f"/conversations/{cid}/turns", json={"message": "thanks"})
    address = str(PLACE["formattedAddress"])
    assert len(sent) == 3
    assert sent[0]["cache_control"] == {"type": "ephemeral"}  # no Maps content yet
    assert "cache_control" not in sent[1]  # it holds Google's whole result
    assert address in json.dumps(sent[1])
    assert sent[2]["cache_control"] == {"type": "ephemeral"}  # the next turn holds the stub
    assert address not in json.dumps(sent[2])
