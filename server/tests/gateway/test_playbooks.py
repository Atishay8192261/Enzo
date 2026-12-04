"""The /playbooks endpoints (ADR 0050): list, show, open (a copy of a built-in first), delete."""

import json
from pathlib import Path

import httpx2
import pytest

from enzo.accounts.service import AccountsService
from enzo.brain.config import load_config
from enzo.config import Settings
from enzo.gateway.app import create_app
from tests.accounts.vaults import file_store
from tests.gateway.test_wiring import accept


async def test_playbooks_are_listed_shown_opened_and_deleted(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ENZO_NO_EDITOR", "1")  # no editor window in a test
    accounts = AccountsService(load_config(), file_store(tmp_path), accept)
    settings = Settings(
        env="test",
        database_url=database_url,
        workspace_dir=tmp_path / "Enzo",
        config_dir=tmp_path / "config",
    )
    app = create_app(settings, accounts=accounts)
    async with (
        app.router.lifespan_context(app),
        httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url="http://e") as c,
    ):
        listed = (await c.get("/playbooks")).json()
        assert listed["folder"].endswith("config/skills")
        assert {p["source"] for p in listed["playbooks"]} == {"built-in"}
        fix = (await c.get("/playbooks/fix-code")).json()
        assert fix["title"] == "Working on code"
        assert "## Check before saying it is done" in fix["text"]
        assert (await c.get("/playbooks/nope")).status_code == 404

        # A built-in can't be deleted; opening it makes the user's own copy to edit.
        assert (await c.delete("/playbooks/fix-code")).status_code == 409
        opened = (await c.post("/playbooks/fix-code/open")).json()
        assert opened == {"location": str(tmp_path / "config/skills/fix-code.md"), "opened": False}
        mine = (await c.get("/playbooks/fix-code")).json()
        assert (mine["source"], mine["replaces_builtin"]) == ("yours", True)

        # Hand edits count at once; a broken file says why and the built-in is followed.
        (tmp_path / "config/skills/fix-code.md").write_text("title: x\nwhen: y\n---\nno checks")
        broken = next(
            p for p in (await c.get("/playbooks")).json()["playbooks"] if p["name"] == "fix-code"
        )
        assert "check the work" in broken["problem"]

        assert (await c.delete("/playbooks/fix-code")).status_code == 204
        back = (await c.get("/playbooks/fix-code")).json()
        assert back["source"] == "built-in"


async def test_a_playbook_is_edited_in_the_app_only_over_what_the_user_saw(
    database_url: str, tmp_path: Path
) -> None:
    accounts = AccountsService(load_config(), file_store(tmp_path), accept)
    settings = Settings(
        env="test",
        database_url=database_url,
        workspace_dir=tmp_path / "Enzo",
        config_dir=tmp_path / "config",
    )
    app = create_app(settings, accounts=accounts)
    mine = tmp_path / "config/skills/fix-code.md"
    async with (
        app.router.lifespan_context(app),
        httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url="http://e") as c,
    ):
        builtin = (await c.get("/playbooks/fix-code")).json()
        assert builtin["seen"] is None
        edited = (
            builtin["text"]
            .replace("title: Working on code", "title: My code steps")
            .replace("when: the user wants", "when: my repos, or the user wants")
        )

        # Editing a built-in one makes the user's own copy, followed from the next message.
        saved = await c.put("/playbooks/fix-code", json={"text": edited, "seen": None})
        assert saved.status_code == 200, saved.text
        body = saved.json()
        assert (body["source"], body["title"]) == ("yours", "My code steps")
        assert body["text"] == mine.read_text() == edited
        assert body["seen"] is not None
        use_skill = app.state.service.registry.get("use_skill")
        assert "fix-code: my repos, or the user wants" in use_skill.description

        # Saved over what the user saw only: a change made meanwhile is never overwritten.
        mine.write_text(edited.replace("My code steps", "Changed in my editor"))
        stale = await c.put("/playbooks/fix-code", json={"text": edited, "seen": body["seen"]})
        assert stale.status_code == 409
        assert "changed after you saw it" in stale.json()["detail"]
        assert "Changed in my editor" in mine.read_text()

        # A file that would not load is refused with the reason; nothing is written.
        fresh = (await c.get("/playbooks/fix-code")).json()
        broken = await c.put(
            "/playbooks/fix-code",
            json={"text": "title: x\nwhen: y\n---\nno checks", "seen": fresh["seen"]},
        )
        assert broken.status_code == 422
        assert "check the work" in broken.json()["detail"]
        assert "Changed in my editor" in mine.read_text()

        # A new one by name; a bad name, unknown fields and a non-JSON body are refused.
        made = await c.put("/playbooks/plan-a-trip", json={"text": edited, "seen": None})
        assert made.status_code == 200
        assert (
            await c.put("/playbooks/Bad_Name", json={"text": edited, "seen": None})
        ).status_code == 422
        extra = {"text": edited, "seen": None, "path": "/etc/passwd"}
        assert (await c.put("/playbooks/plan-a-trip", json=extra)).status_code == 422
        # A web page can send text/plain without asking first: it must never write a playbook.
        plain = await c.put(
            "/playbooks/web-page",
            content=json.dumps({"text": edited, "seen": None}),
            headers={"content-type": "text/plain"},
        )
        assert plain.status_code == 422
        assert not (tmp_path / "config/skills/web-page.md").exists()
        assert (await c.get("/playbooks/..%2Fsecrets")).status_code == 404
