"""A visitor's Enzo in the hosted demo (ADR 0103) keeps to its own folders and the chat."""

from pathlib import Path

import httpx2
import pytest

from enzo.accounts.service import AccountsService
from enzo.brain.config import load_config
from enzo.config import Settings
from enzo.gateway.app import create_app
from enzo.gateway.demo import NOT_IN_DEMO, TOOLBOXES_LEFT_OUT, refused
from enzo.store.repository import Store
from tests.accounts.vaults import file_store
from tests.gateway.test_api import new_conversation, service
from tests.gateway.test_wiring import accept


async def test_a_demo_enzo_has_no_shell_browser_desktop_code_or_media_tools(
    database_url: str, tmp_path: Path
) -> None:
    found: dict[bool, tuple[set[str], set[str]]] = {}
    for demo in (False, True):
        accounts = AccountsService(load_config(), file_store(tmp_path / str(demo)), accept)
        settings = Settings(
            env="test",
            database_url=database_url,
            workspace_dir=tmp_path / "Enzo",
            desktop=True,
            demo=demo,
        )
        app = create_app(settings, accounts=accounts)
        async with app.router.lifespan_context(app):
            registry = app.state.service.registry
            found[demo] = ({t.name for t in registry.all()}, set(registry.toolboxes()))
    names, boxes = found[False]
    assert "run_command" in names
    assert boxes >= TOOLBOXES_LEFT_OUT
    demo_names, demo_boxes = found[True]
    assert "run_command" not in demo_names
    assert not demo_boxes & TOOLBOXES_LEFT_OUT
    # Everything else stays: chat, memory, files in its own folder, documents, schedule.
    assert {"read_file", "create_file", "remember", "web_search", "remind"} <= demo_names
    assert {"files", "documents", "schedule"} <= demo_boxes


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/api/connectors"),
        ("POST", "/connections/anthropic"),
        ("DELETE", "/connections/openai"),
        ("POST", "/logins/unlock"),
        ("POST", "/note-folders"),
        ("POST", "/projects"),
        ("POST", "/update"),
        ("POST", "/phone/test"),
        ("POST", "/about/open"),
        ("POST", "/playbooks/weekly/open"),
        ("POST", "/auth/web-code"),
        ("PUT", "/conversations/c_1/brain"),
    ],
)
async def test_a_demo_enzo_refuses_changes_outside_the_chat(
    store: Store, method: str, path: str
) -> None:
    app = create_app(Settings(env="test", demo=True), service=service(store, {}))
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://enzo") as c:
        answer = await c.request(method, path)
        assert answer.status_code == 403
        assert answer.json() == {"detail": NOT_IN_DEMO}


async def test_a_demo_enzo_still_chats(store: Store) -> None:
    app = create_app(Settings(env="test", demo=True), service=service(store, {}))
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://enzo") as c:
        await new_conversation(c)
        assert (await c.get("/connectors")).status_code != 403  # reading stays open
    assert not refused("POST", "/playbooks/weekly")
    assert not refused("GET", "/connections")
    assert not refused("POST", "/connectorsx")
