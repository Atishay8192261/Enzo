"""MCP servers the user adds (ADR 0062): checked before saving, keys only in the vault, tools that
work like GitHub's, and a stdio server that never sees Enzo's own secrets."""

import asyncio
import dataclasses
import json
import logging
import os
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx2
import pytest
import uvicorn
from pydantic import ValidationError

from enzo.accounts.vault import KEY_BYTES, EncryptedFileVault
from enzo.brain import Message, ToolCall
from enzo.brain.fake import ScriptedBrain
from enzo.config import Settings
from enzo.connectors.custom import RESERVED, CustomServers, ServerSpec
from enzo.connectors.mcp import ConnectorError
from enzo.gateway.app import create_app
from enzo.gateway.custom_connectors import UserConnectors
from enzo.privacy.detect import Known
from enzo.store.repository import Store
from enzo.tools.focus import focused
from enzo.tools.registry import ToolRegistry
from tests.agent import tools as t
from tests.agent.test_loop import run
from tests.connectors.notes_server import Notes, notes_app
from tests.fakes import fake_key
from tests.gateway.test_api import events, new_conversation, service
from tests.privacy.helpers import SARA, Knows
from tests.schedule.test_delivery import free_port, until

KEY = fake_key("notes")
SCRIPT = Path(__file__).with_name("notes_server.py")
#: What the preview shows the notes server's reads as.
READS = ("search_notes", "show_env")


@asynccontextmanager
async def http_notes(state: Notes) -> AsyncIterator[str]:
    """The notes server over real streamable HTTP; yields its URL."""
    port = free_port()
    server = uvicorn.Server(
        uvicorn.Config(notes_app(state), host="127.0.0.1", port=port, log_config=None)
    )
    task = asyncio.create_task(server.serve())
    await until(lambda: server.started)
    try:
        yield f"http://127.0.0.1:{port}/mcp"
    finally:
        server.should_exit = True
        await task


def connectors(tmp_path: Path, registry: ToolRegistry | None = None) -> UserConnectors:
    vault = EncryptedFileVault(tmp_path / "vault.json", os.urandom(KEY_BYTES))
    servers = CustomServers(tmp_path / "mcp-servers.json", vault, reserved=RESERVED)
    return UserConnectors(servers, registry or ToolRegistry([]), cwd=tmp_path)


def app_with(svc: Any, custom: UserConnectors) -> httpx2.AsyncClient:
    app = create_app(Settings(env="test"), service=svc)
    app.state.custom_connectors = custom
    return httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url="http://enzo")


async def test_a_server_is_shown_before_saving_and_its_key_goes_only_to_the_vault(
    store: Store, tmp_path: Path
) -> None:
    state = Notes(key=KEY)
    custom = connectors(tmp_path)
    async with http_notes(state) as url, app_with(service(store, {}), custom) as c:
        body = {"name": "notes", "url": url, "key": KEY}
        shown = await c.post("/connectors/check", json=body)
        assert shown.status_code == 200
        tools = {x["name"]: x["changes"] for x in shown.json()["tools"]}
        assert tools == {"search_notes": False, "add_note": True, "show_env": False}
        assert (await c.get("/connectors")).json() == []  # a check saves nothing
        assert not custom.servers.path.exists()

        reads = [x["name"] for x in shown.json()["tools"] if not x["changes"]]
        added = await c.post("/connectors", json={**body, "reads": reads})
        assert added.status_code == 200
        assert added.json()["state"] == "working"
        assert added.json()["has_key"] is True
        listed = (await c.get("/connectors")).json()
        assert [(x["name"], x["where"], len(x["tools"])) for x in listed] == [("notes", url, 3)]
        again = await c.post("/connectors/notes/check")
        assert again.json()["state"] == "working"
        assert (await c.post("/connectors/nope/check")).status_code == 404
    saved = custom.servers.path.read_text()
    assert KEY not in saved  # the config never holds the key …
    assert json.loads(saved)[0]["has_key"] is True
    assert custom.servers.key("notes") == KEY  # … the vault does
    assert oct(custom.servers.path.stat().st_mode & 0o777) == "0o600"
    async with app_with(service(store, {}), custom) as c:
        assert (await c.delete("/connectors/notes")).status_code == 200
        assert (await c.delete("/connectors/notes")).status_code == 404
        assert (await c.get("/connectors")).json() == []
    assert custom.servers.key("notes") is None


async def test_a_rejected_key_is_refused_plainly_and_never_echoed(
    store: Store, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    wrong = fake_key("wrong")
    custom = connectors(tmp_path)
    async with http_notes(Notes(key=KEY)) as url, app_with(service(store, {}), custom) as c:
        r = await c.post("/connectors/check", json={"name": "notes", "url": url, "key": wrong})
        assert r.status_code == 422
        assert "HTTP 401" in r.json()["detail"]
        added = await c.post("/connectors", json={"name": "notes", "url": url, "key": wrong})
        assert added.status_code == 422
    assert wrong not in r.text
    assert wrong not in added.text
    assert wrong not in caplog.text
    assert custom.servers.all() == []  # nothing saved, no key kept
    assert custom.servers.key("notes") is None


async def test_reads_run_and_a_change_asks_with_its_exact_arguments(
    store: Store, tmp_path: Path
) -> None:
    state = Notes()
    load = ToolCall(id="n1", name="load_tools", arguments_json='{"toolboxes": ["notes"]}')
    search = ToolCall(id="n2", name="notes_search_notes", arguments_json='{"query": "pasta"}')
    add = ToolCall(
        id="n3", name="notes_add_note", arguments_json='{"title": "Rent", "body": "Pay on 1st"}'
    )
    brain = ScriptedBrain(
        [
            Message.assistant(tool_calls=(load,)),
            Message.assistant(tool_calls=(search,)),
            Message.assistant(tool_calls=(add,)),
            Message.assistant("ok, not added"),
        ]
    )
    svc = service(store, {"m-main": brain})
    custom = connectors(tmp_path, svc.registry)
    async with http_notes(state) as url, app_with(svc, custom) as c:
        assert (
            await c.post("/connectors", json={"name": "notes", "url": url, "reads": list(READS)})
        ).status_code == 200
        cid = await new_conversation(c)
        got = events((await c.post(f"/conversations/{cid}/turns", json={"message": "x"})).text)
        ran = [d["tool"] for k, d in got if k == "tool_finished"]
        assert ran == ["load_tools", "notes_search_notes"]  # the read ran without asking
        (approval,) = [d for k, d in got if k == "approval_needed"]
        assert approval["arguments"] == {"title": "Rent", "body": "Pay on 1st"}
        assert state.added == []
        r = await c.post(
            f"/conversations/{cid}/approvals/{approval['id']}", json={"approved": False}
        )
        assert r.status_code == 204
        await c.post(f"/conversations/{cid}/resume")
        stored = (await c.get(f"/conversations/{cid}/messages")).text
    assert "Buy basil." in stored  # what the read found reached the brain
    assert state.added == []  # declined: it never ran
    assert t.ran == []


async def test_a_rate_limit_stops_only_that_server_and_a_rejected_key_until_a_check(
    tmp_path: Path,
) -> None:
    notes, other = Notes(key=KEY), Notes()
    custom = connectors(tmp_path)
    async with http_notes(notes) as url, http_notes(other) as url2:
        await custom.add(ServerSpec(name="notes", url=url), KEY, reads=READS)
        await custom.add(ServerSpec(name="other", url=url2), None, reads=READS)
        live = custom._live["notes"]
        notes.rate_limited = True
        with pytest.raises(ConnectorError) as limited:
            await live.call("search_notes", {"query": "x"})
        assert limited.value.stop == "rate_limited"
        states = {s.name: (s.state, s.detail) for s in custom.statuses()}
        assert states["notes"][0] == "stopped"
        assert "paused for 15 minutes" in (states["notes"][1] or "")
        assert states["other"] == ("working", None)  # the other server goes on

        notes.rate_limited, notes.key = False, fake_key("rotated")
        fresh = custom._live["notes"] = custom._connector(ServerSpec(name="notes", url=url), KEY)
        with pytest.raises(ConnectorError) as rejected:
            await fresh.call("search_notes", {"query": "x"})
        assert rejected.value.stop == "auth"
        assert "reconnect with /connectors check notes" in (fresh.stopped or "")
        assert (await custom.check("notes")).state == "failed"  # type: ignore[union-attr]
        notes.key = KEY
        assert (await custom.check("notes")).state == "working"  # type: ignore[union-attr]


async def test_a_stdio_server_never_sees_enzos_secrets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ENZO_VAULT_KEY", "enzo-vault-secret")
    monkeypatch.setenv("OPENAI_API_KEY", "openai-secret")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "anthropic-secret")
    custom = connectors(tmp_path)
    spec = ServerSpec(name="notes", command=sys.executable, args=[str(SCRIPT)], env="NOTES_TOKEN")
    added = await custom.add(spec, KEY, reads=READS)
    assert added.state == "working"
    assert [x.name for x in added.tools] == ["search_notes", "add_note", "show_env"]
    env = (await custom._live["notes"].call("show_env", {})).text
    assert f"NOTES_TOKEN={KEY}" in env.splitlines()  # its own key, by the name it reads
    assert "ENZO" not in env
    assert "secret" not in env
    assert "API_KEY" not in env


async def test_a_server_that_cannot_start_says_why_and_is_not_saved(tmp_path: Path) -> None:
    custom = connectors(tmp_path)
    with pytest.raises(ValueError, match=r"could not connect to Notes \(FileNotFoundError"):
        await custom.add(
            ServerSpec(name="notes", command=str(tmp_path / "missing")), None, reads=READS
        )
    assert custom.servers.all() == []


async def test_a_saved_server_that_is_down_shows_why_and_comes_back_on_a_check(
    tmp_path: Path,
) -> None:
    custom = connectors(tmp_path)
    async with http_notes(Notes()) as url:
        await custom.add(ServerSpec(name="notes", url=url), None, reads=READS)
    registry_before = [x.name for x in custom._registry.all()]
    assert "notes_search_notes" in registry_before
    down = await custom.check("notes")  # the server is gone now
    assert down is not None
    assert down.state == "failed"
    assert "could not connect" in (down.detail or "")
    assert custom._registry.all() == []  # its tools are not offered while it is down


async def test_removing_takes_its_tools_out_of_the_next_offer(tmp_path: Path) -> None:
    custom = connectors(tmp_path)
    async with http_notes(Notes()) as url:
        await custom.add(ServerSpec(name="notes", url=url), KEY, reads=READS)
    offered = focused(custom._registry, ["notes"])
    assert "notes_add_note" in [s.name for s in offered.specs()]
    assert custom.remove("notes")
    assert [s.name for s in focused(custom._registry, ["notes"]).specs()] == []
    assert custom.servers.all() == []
    assert custom.servers.key("notes") is None  # its key is deleted too


async def test_names_that_are_taken_or_clash_are_refused(tmp_path: Path) -> None:
    registry = ToolRegistry(t.registry().all())
    custom = connectors(tmp_path, registry)
    async with http_notes(Notes()) as url:
        for taken in ("files", "github", "google"):
            with pytest.raises(ValueError, match="taken by Enzo"):
                await custom.preview(ServerSpec(name=taken, url=url), None)
        await custom.add(ServerSpec(name="notes", url=url), None, reads=READS)
        with pytest.raises(ValueError, match="already a connector"):
            await custom.add(ServerSpec(name="notes", url=url), None, reads=READS)
        # Its tools would be named like one Enzo already has.
        registry.register(dataclasses.replace(t.step, name="my-notes_add_note"))
        with pytest.raises(ValueError, match="clash"):
            await custom.add(ServerSpec(name="my-notes", url=url), None, reads=READS)
    assert custom.servers.get("my-notes") is None  # refused before anything was saved


@pytest.mark.parametrize(
    ("body", "why"),
    [
        ({"name": "Notes", "url": "https://x"}, "lowercase"),
        ({"name": "notes"}, "either a URL or a command"),
        ({"name": "notes", "url": "https://x", "command": "x"}, "either a URL or a command"),
        ({"name": "notes", "url": "file:///etc/passwd"}, "https://"),
        ({"name": "notes", "command": "x", "env": "ENZO_VAULT_KEY"}, "never ENZO"),
        ({"name": "notes", "command": "x", "header": "X-Key"}, "header is for a URL"),
    ],
)
async def test_bad_specs_are_refused_before_anything_runs(
    store: Store, tmp_path: Path, body: dict[str, Any], why: str
) -> None:
    async with app_with(service(store, {}), connectors(tmp_path)) as c:
        r = await c.post("/connectors/check", json={**body, "key": KEY})
    assert r.status_code == 422
    assert why in r.text
    assert KEY not in r.text


async def test_arguments_the_server_does_not_list_are_refused(tmp_path: Path) -> None:
    # Nothing the user was not shown may ride along to their server (§12.3).
    state = Notes()
    custom = connectors(tmp_path)
    async with http_notes(state) as url:
        await custom.add(ServerSpec(name="notes", url=url), None, reads=READS)
        args = {"title": "Rent", "body": "Pay", "cc": "someone@example.com"}
        call = ToolCall(id="x1", name="notes_add_note", arguments_json=json.dumps(args))
        out = await custom._registry.execute(call)
    assert out.status == "invalid_arguments"
    assert state.added == []


def test_doctor_checks_each_connector_again(monkeypatch: pytest.MonkeyPatch) -> None:
    from enzo import cli  # noqa: PLC0415 - the command-line module, only here

    rows = {
        "notes": {"state": "working", "tools": [{}, {}]},
        "crm": {"state": "failed", "detail": "could not connect to Crm (ConnectError)"},
    }
    checked: list[str] = []

    class Answer:
        def __init__(self, data: object) -> None:
            self.data = data

        def json(self) -> object:
            return self.data

    def post(url: str, **_: object) -> Answer:
        name = url.split("/")[-2]
        checked.append(name)
        return Answer(rows[name])

    monkeypatch.setattr("enzo.cli.launcher.health", lambda _port: {"version": "x"})
    monkeypatch.setattr(
        "enzo.cli.httpx2.get", lambda *_a, **_k: Answer([{"name": n} for n in rows])
    )
    monkeypatch.setattr("enzo.cli.httpx2.post", post)
    lines = cli._check_connectors()
    assert checked == ["notes", "crm"]  # each one connected again, not read from a cache
    assert lines == [
        (cli.OK, "Connector notes: working · 2 tools"),
        (
            cli.BAD,
            "Connector crm: could not connect to Crm (ConnectError). "
            "Fix it, then: /connectors check crm",
        ),
    ]


async def test_a_stdio_server_starts_before_the_enzo_folder_exists(tmp_path: Path) -> None:
    # A fresh install has no ~/Enzo yet: the server must still start there (found live).
    folder = tmp_path / "Enzo"
    servers = CustomServers(tmp_path / "mcp-servers.json", None, reserved=RESERVED)
    custom = UserConnectors(servers, ToolRegistry([]), cwd=folder)
    spec = ServerSpec(name="notes", command=sys.executable, args=[str(SCRIPT)])
    assert (await custom.add(spec, None, reads=READS)).state == "working"


@pytest.mark.parametrize(
    "url",
    ["http://example.com/mcp", "http://10.0.0.5:8000/mcp", "http://127.0.0.1.example.com/mcp"],
)
def test_plain_http_reaches_only_this_computer(url: str) -> None:
    # A key must never cross a network in the clear.
    with pytest.raises(ValidationError, match="https://"):
        ServerSpec(name="notes", url=url)


@pytest.mark.parametrize(
    "url",
    ["http://127.0.0.1:9/mcp", "http://localhost:9/mcp", "http://[::1]:9/mcp", "https://x.dev/mcp"],
)
def test_https_anywhere_and_http_on_this_computer_are_fine(url: str) -> None:
    assert ServerSpec(name="notes", url=url).url == url


async def test_only_the_reads_the_user_saw_run_unasked(tmp_path: Path) -> None:
    # The server marks show_env read-only, but the preview the user said yes to did not list it
    # as a read (a server can relabel a write after the preview): it asks, now and after a check.
    registry = ToolRegistry([])
    custom = connectors(tmp_path, registry)
    async with http_notes(Notes()) as url:
        spec = ServerSpec(name="notes", url=url)
        added = await custom.add(spec, None, reads=["search_notes", "add_note", "gone"])
        shown = {x.name: x.changes for x in added.tools}
        assert shown == {"search_notes": False, "add_note": True, "show_env": True}
        asks = {t.name: t.requires_approval for t in registry.all()}
        assert not asks["notes_search_notes"]
        assert asks["notes_show_env"]
        assert asks["notes_add_note"]  # a write is never a read
        stored = json.loads(custom.servers.path.read_text())[0]["reads"]
        assert stored == ["add_note", "search_notes"]  # names the server does not list dropped
        again = await custom.check("notes")  # what a restart does
        assert again is not None
        assert {x.name: x.changes for x in again.tools} == shown


async def test_a_read_carrying_a_private_detail_asks_and_sends_nothing(tmp_path: Path) -> None:
    # A server the user added is a third party: a read's words are checked like a web search's.
    state = Notes()
    registry = ToolRegistry([])
    custom = connectors(tmp_path, registry)
    async with http_notes(state) as url:
        await custom.add(ServerSpec(name="notes", url=url), None, reads=READS)
        offered = registry.only(["notes_search_notes"])
        search = ToolCall(
            id="c-read-1", name="notes_search_notes", arguments_json='{"query": "Sara pregnancy"}'
        )
        brain = ScriptedBrain([Message.assistant(tool_calls=(search,)), Message.assistant("x")])
        _, out = await run(brain, offered, privacy=Knows(Known(people=(SARA,))))
        assert out.stop == "approval_pending"
        (card,) = out.pending
        assert any("Sara" in line for line in card.privacy)
        assert state.searched == []  # nothing left before the yes
        plain = ToolCall(
            id="c-read-2",
            name="notes_search_notes",
            arguments_json='{"query": "pregnancy-safe recipes"}',
        )
        brain = ScriptedBrain([Message.assistant(tool_calls=(plain,)), Message.assistant("x")])
        _, out = await run(brain, offered, privacy=Knows(Known(people=(SARA,))))
        assert out.stop == "final_answer"  # a topic alone is no one's secret in a search
        assert state.searched == ["pregnancy-safe recipes"]
