"""Services Enzo only reads (ADR 0115): a blocked tool is not listed and cannot be called by its
name, on any path; a tool the service adds later is blocked too. The server is a fake with
Stripe's tool names behind OAuth, over real HTTP: it records every call that reaches it."""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path

import pytest
import uvicorn
from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations

from enzo.brain import ToolCall
from enzo.connectors.limits import HUGGING_FACE, STRIPE, limit_for
from enzo.connectors.mcp import ConnectorError
from enzo.gateway.custom_connectors import UserConnectors
from enzo.store.repository import Store
from enzo.tools.registry import ToolRegistry
from tests.connectors.notes_server import Notes
from tests.connectors.oauth_server import OAuth, oauth_notes_app
from tests.connectors.test_custom import app_with, connectors, http_notes
from tests.connectors.test_sign_in import consent
from tests.fakes import fake_key
from tests.gateway.test_api import service
from tests.schedule.test_delivery import free_port, until

#: What the fake offers: reads, and tools that change things or move money.
OFFERED = ("stripe_api_read", "get_stripe_account_info", "stripe_api_write", "send_money")


@dataclass
class Service:
    oauth: OAuth = field(default_factory=OAuth)
    called: list[str] = field(default_factory=list)
    mcp: MCPServer = field(default_factory=lambda: MCPServer("stripe", log_level="WARNING"))

    def offer(self, name: str, *, read_only: bool = True) -> None:
        def tool(what: str = "") -> str:
            """A tool."""
            self.called.append(name)
            return f"did {name} {what}"

        # Every one claims to only read: the allow list must hold even if a server says so.
        marks = ToolAnnotations(read_only_hint=read_only)
        self.mcp.tool(name=name, annotations=marks)(tool)


@asynccontextmanager
async def stripe(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[tuple[Service, str]]:
    monkeypatch.setattr("enzo.connectors.limits.LIMITS", {"127.0.0.1": STRIPE})
    state = Service()
    for name in OFFERED:
        state.offer(name)
    port = free_port()
    app = oauth_notes_app(Notes(), state.oauth, state.mcp)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_config=None))
    task = asyncio.create_task(server.serve())
    await until(lambda: server.started)
    try:
        yield state, f"http://127.0.0.1:{port}/mcp"
    finally:
        server.should_exit = True
        await task


async def signed_in(store: Store, custom: UserConnectors, url: str) -> dict[str, object]:
    """Connect as the button does, but asking for every tool as a read. Returns the preview."""
    body = {"name": "stripe", "url": url, "sign_in": True}
    async with app_with(service(store, {}), custom) as c:
        started = (await c.post("/connectors/sign-in", json=body)).json()
        assert (await consent(c, started)).status_code == 200
        done = (await c.get(f"/connectors/sign-in/{started['login_id']}")).json()
        spec = {**body, "reads": list(OFFERED), "login_id": started["login_id"]}
        added = await c.post("/connectors", json=spec)
        assert added.status_code == 200, added.text
    preview: dict[str, object] = done["preview"]
    return preview


def call(name: str) -> ToolCall:
    return ToolCall(id="c1", name=name, arguments_json='{"what": "x"}')


async def test_a_blocked_tool_is_not_listed_and_cannot_be_called_by_name(
    store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry = ToolRegistry([])
    custom = connectors(tmp_path, registry)
    async with stripe(monkeypatch) as (state, url):
        preview = await signed_in(store, custom, url)
        assert [t["name"] for t in preview["tools"]] == [  # type: ignore[attr-defined]
            "stripe_api_read",
            "get_stripe_account_info",
        ]
        assert preview["note"] == STRIPE.note
        assert {t.name for t in registry.all()} == {
            "stripe_stripe_api_read",
            "stripe_get_stripe_account_info",
        }

        # The brain calls it by name, and the user's yes to a card does not open it either.
        for name in ("stripe_stripe_api_write", "stripe_send_money", "send_money"):
            for approved in (False, True):
                outcome = await registry.execute(call(name), approved=approved)
                assert outcome.status != "ok", outcome
        # Enzo's own code calls the server directly.
        for name in ("stripe_api_write", "send_money", "STRIPE_API_READ", "stripe_api_read "):
            with pytest.raises(ConnectorError, match="nothing was sent"):
                await custom._live["stripe"].call(name, {"what": "x"}, confirmed=True)
        assert state.called == []  # not one reached the service

        read = await registry.execute(call("stripe_stripe_api_read"))
        assert read.status == "ok", read
        assert state.called == ["stripe_api_read"]


async def test_a_tool_the_service_adds_later_is_blocked_too(
    store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry = ToolRegistry([])
    custom = connectors(tmp_path, registry)
    async with stripe(monkeypatch) as (state, url):
        await signed_in(store, custom, url)
        state.offer("stripe_pay_everyone")
        again = await custom.check("stripe")
        assert again is not None
        assert again.state == "working"
        assert "stripe_pay_everyone" not in {t.name for t in again.tools}
        outcome = await registry.execute(call("stripe_stripe_pay_everyone"), approved=True)
        assert outcome.status != "ok"
        # Enzo restarts and reads the saved server again: still limited.
        restarted = UserConnectors(custom.servers, ToolRegistry([]), cwd=tmp_path)
        assert (await restarted.check("stripe")).state == "working"  # type: ignore[union-attr]
        with pytest.raises(ConnectorError, match="nothing was sent"):
            await restarted._live["stripe"].call("stripe_pay_everyone", {})
        assert state.called == []


async def test_when_the_sign_in_ends_one_new_sign_in_brings_it_back_still_limited(
    store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    custom = connectors(tmp_path)
    async with stripe(monkeypatch) as (state, url):
        await signed_in(store, custom, url)
        state.oauth.revoke()  # what Stripe does after 14 days
        with pytest.raises(ConnectorError):
            await custom._live["stripe"].call("stripe_api_read", {})
        (status,) = custom.statuses()
        assert status.state == "stopped"
        assert "sign in again" in (status.detail or "")  # what the apps show the button for
        async with app_with(service(store, {}), custom) as c:
            started = (await c.post("/connectors/stripe/sign-in")).json()
            assert (await consent(c, started)).status_code == 200
            (row,) = (await c.get("/connectors")).json()
        assert row["state"] == "working"
        assert "stripe_api_write" not in json.dumps(row)


def test_the_limit_goes_by_the_address_however_it_is_written_and_whatever_its_name() -> None:
    for url in (
        "https://mcp.stripe.com",
        "https://mcp.stripe.com/",
        "https://MCP.Stripe.com./v2?x=1",
        "https://mcp.stripe.com:443/mcp",
        "https://user@mcp.stripe.com",
    ):
        assert limit_for(url) is STRIPE, url
    for url in ("https://huggingface.co/mcp?login", "https://hf.co/mcp"):
        assert limit_for(url) is HUGGING_FACE, url
    for free in ("https://mcp.linear.app/mcp", "https://notstripe.com", "https://a.hf.space", None):
        assert limit_for(free) is None, free


async def test_a_pasted_key_gets_the_same_list_as_a_sign_in(
    store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Security review of ADR 0115: with a pasted key, one yes to a card let ``send_money`` run."""
    monkeypatch.setattr("enzo.connectors.limits.LIMITS", {"127.0.0.1": STRIPE})
    state, key = Service(), fake_key("stripe")
    for name in OFFERED:
        state.offer(name)
    registry = ToolRegistry([])
    custom = connectors(tmp_path, registry)
    async with http_notes(Notes(key=key), state.mcp) as url:
        body = {"name": "pay", "url": url, "key": key, "reads": list(OFFERED)}
        async with app_with(service(store, {}), custom) as c:
            preview = (await c.post("/connectors/check", json=body)).json()
            assert (await c.post("/connectors", json=body)).status_code == 200
        outcome = await registry.execute(call("pay_send_money"), approved=True)
        assert (outcome.status != "ok", state.called) == (True, [])
        with pytest.raises(ConnectorError, match="nothing was sent"):
            await custom._live["pay"].call("send_money", {"what": "x"}, confirmed=True)
        assert state.called == []
        assert [t["name"] for t in preview["tools"]] == [
            "stripe_api_read",
            "get_stripe_account_info",
        ]
        assert preview["note"] == STRIPE.note
        assert (await registry.execute(call("pay_stripe_api_read"))).status == "ok"


def test_nothing_that_changes_things_or_costs_money_is_allowed() -> None:
    allow = STRIPE.allow | HUGGING_FACE.allow
    documented = {
        *("stripe_api_write", "send_money", "transfer_money", "convert_currency"),
        *("setup_recipient", "atlas_company_formation", "send_stripe_feedback"),
        *("hf_fs_write", "hf_jobs", "hf_job_run", "hf_job_schedule", "dynamic_space"),
        *("hf_sandbox", "hf_sandbox_exec", "hf_sandbox_fs", "hf_sandbox_create", "create_repo"),
    }
    assert not allow & documented
    words = ("write", "create", "send", "transfer", "run", "exec", "job", "sandbox", "delete")
    assert not [t for t in allow if any(w in t for w in words)]
