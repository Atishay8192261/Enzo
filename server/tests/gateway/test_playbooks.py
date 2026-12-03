"""The /playbooks endpoints (ADR 0050): list, show, open (a copy of a built-in first), delete."""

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
