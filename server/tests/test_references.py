"""``@`` file references: what a message may name (EZ-08, ADR 0076)."""

import shutil
import subprocess
import threading
from pathlib import Path

import httpx2
import pytest
from pydantic import SecretStr

from enzo import references
from enzo.brain.fake import ScriptedBrain
from enzo.coding import Project
from enzo.coding.search import kept
from enzo.config import Settings
from enzo.gateway.app import create_app
from enzo.references import Found, rank, search
from enzo.store.repository import Store
from enzo.tools.files import Workspace
from tests.gateway.test_files import service


def plant(root: Path, *files: str) -> None:
    for name in files:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(name)


def enzo_folder(tmp_path: Path) -> Path:
    folder = tmp_path / "Enzo"
    plant(
        folder,
        "Documents/plan.docx",
        "notes/plan.md",
        "notes/shopping.md",
        ".enzo/changes.jsonl",
        ".private/plan-keys.txt",
        "notes/.plan-hidden.md",
        "notes/.env",
        "notes/credentials.json",
    )
    (tmp_path / "outside-plan.txt").write_text("not in the folder")
    (folder / "plan-link.txt").symlink_to(tmp_path / "outside-plan.txt")
    return folder


def project(tmp_path: Path) -> Project:
    root = tmp_path / "code" / "app"
    plant(root, "src/planner.py", "build/plan.out", ".github/plan.yml", ".env")
    (root / ".gitignore").write_text("build/\n")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)  # noqa: S607 - the test's own
    (root / ".git" / "plan-notes").write_text("inside .git")
    return Project(id=1, name="app", path=root)


async def test_only_files_enzo_may_read_are_offered(tmp_path: Path) -> None:
    folder = enzo_folder(tmp_path)
    app = project(tmp_path)
    found = await search("plan", Workspace(folder), [app])
    assert {(f.path, f.where) for f in found} == {
        ("Documents/plan.docx", "Enzo folder"),
        ("notes/plan.md", "Enzo folder"),
        (f"{app.path}/src/planner.py", "app"),
    }
    # Never: Enzo's own folder, hidden files and folders, key files, a link out of the folder,
    # .git, or what the project's .gitignore leaves out.
    everything = await search("", Workspace(folder), [app])
    paths = {f.path for f in everything}
    assert "notes/shopping.md" in paths
    assert not [p for p in paths if "/." in f"/{p}" or "credentials" in p or "link" in p]
    assert not [p for p in paths if "build/" in p]


@pytest.mark.parametrize("ripgrep", [True, False])
async def test_a_link_to_a_hidden_or_key_file_is_never_offered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ripgrep: bool
) -> None:
    """Judged by where a link leads, not by its own name (Codex's review of #154). Without
    ripgrep the project is walked, links included."""
    if not ripgrep:
        monkeypatch.setattr(shutil, "which", lambda _name: None)
    folder = enzo_folder(tmp_path)
    (folder / "notes/meeting.md").symlink_to(folder / ".enzo/changes.jsonl")
    (folder / "notes/keys.md").symlink_to(folder / "notes/.env")
    (folder / "notes/creds.md").symlink_to(folder / "notes/credentials.json")
    (folder / "notes/fine.md").symlink_to(folder / "notes/shopping.md")
    app = project(tmp_path)
    (app.path / "src/settings.py").symlink_to(app.path / ".env")
    (app.path / "src/history.txt").symlink_to(app.path / ".git/plan-notes")
    paths = {f.path for f in await search("", Workspace(folder), [app])}
    assert "notes/fine.md" in paths
    leaked = {"notes/meeting.md", "notes/keys.md", "notes/creds.md"} & paths
    assert not leaked
    assert not {p for p in paths if p.endswith(("src/settings.py", "src/history.txt"))}


async def test_paths_that_lead_out_are_never_offered(tmp_path: Path) -> None:
    folder = enzo_folder(tmp_path)
    for typed in ("../", "..", "outside", "~"):
        found = await search(typed, Workspace(folder), [])
        assert not [f for f in found if "outside" in f.path or ".." in f.path], typed


async def test_a_moved_project_offers_nothing_and_breaks_nothing(tmp_path: Path) -> None:
    folder = enzo_folder(tmp_path)
    gone = Project(id=2, name="gone", path=tmp_path / "nowhere")
    found = await search("plan", Workspace(folder), [gone])
    assert {f.path for f in found} == {"Documents/plan.docx", "notes/plan.md"}


async def test_a_big_project_is_checked_off_the_event_loop_and_only_up_to_the_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = project(tmp_path)
    plant(app.path, *(f"src/mod{i}.py" for i in range(30)))
    checked: list[bool] = []

    def watched(root: Path, relative: str) -> bool:
        checked.append(threading.current_thread() is threading.main_thread())
        return kept(root, relative)

    monkeypatch.setattr(references, "kept", watched)
    monkeypatch.setattr(references, "MAX_LISTED", 5)
    found = await references.project_files(app)
    assert len(found) == 5
    assert checked
    assert not any(checked)  # never on the gateway's loop (Devin, #154)
    assert len(checked) <= 6  # stops at the budget, not after every file


async def test_the_budget_keeps_the_first_files_by_name_whatever_order_they_are_listed_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = project(tmp_path)
    names = [*(f"z_gen/f{i}.py" for i in range(5)), "src/planner.py"]
    plant(app.path, *names)

    async def unsorted(*_: object, **__: object) -> list[str]:
        return names  # generated files first, as ripgrep may list them

    monkeypatch.setattr(references, "listed", unsorted)
    monkeypatch.setattr(references, "MAX_LISTED", 5)
    found = await search("planner.py", Workspace(tmp_path / "enzo"), [app])
    assert [f.path for f in found] == [f"{app.shown}/src/planner.py"]  # (Devin, #154)


def test_the_best_match_comes_first_then_the_newest() -> None:
    def at(path: str, modified: float) -> Found:
        return Found(path, "Enzo folder", path, modified)

    files = [
        at("archive/old-plan.md", 9),  # holds it in the name
        at("plan/notes.txt", 8),  # only the folder holds it
        at("plan.md", 1),  # starts with it, older
        at("plans.md", 5),  # starts with it, newer
        at("pxlxaxn.md", 10),  # only loosely
        at("other.md", 11),  # not at all
    ]
    assert [f.path for f in rank("PLAN", files)] == [
        "plans.md",
        "plan.md",
        "archive/old-plan.md",
        "plan/notes.txt",
        "pxlxaxn.md",
    ]
    # Nothing typed yet: the newest first.
    assert [f.path for f in rank("", files)][:2] == ["other.md", "pxlxaxn.md"]
    assert len(rank("", [at(f"f{i}.md", i) for i in range(50)])) == 20


class Granted:
    def __init__(self, *projects: Project) -> None:
        self.projects = list(projects)

    async def all(self) -> list[Project]:
        return self.projects


async def test_the_apps_ask_the_gateway(store: Store, tmp_path: Path) -> None:
    folder = enzo_folder(tmp_path)
    app = create_app(
        Settings(env="test", api_token=SecretStr("t")),
        service=service(store, ScriptedBrain([]), folder),
    )
    app.state.projects = Granted(project(tmp_path))
    headers = {"Authorization": "Bearer t"}
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://enzo") as c:
        assert (await c.get("/files", params={"q": "plan"})).status_code == 401
        r = await c.get("/files", params={"q": "plan.d"}, headers=headers)
        assert r.status_code == 200
        # The name holds it, so it comes before a looser match.
        assert r.json() == [
            {"path": "Documents/plan.docx", "where": "Enzo folder"},
            {"path": "notes/plan.md", "where": "Enzo folder"},
        ]
        r = await c.get("/files", params={"q": "planner"}, headers=headers)
        assert r.json() == [{"path": f"{tmp_path}/code/app/src/planner.py", "where": "app"}]
        assert (await c.get("/files", params={"q": "x" * 201}, headers=headers)).status_code == 422
        # Saving a file still works next to the search.
        assert (await c.get("/files/notes/plan.md", headers=headers)).text == "notes/plan.md"
