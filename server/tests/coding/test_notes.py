"""A project's own notes for agents (EZ-11, ADR 0041): AGENTS.md (else CLAUDE.md) goes, fenced,
with the first fenced code step in that project each turn."""

import json
from pathlib import Path
from typing import Any

import httpx2
import pytest
from fastapi import Depends, FastAPI

from enzo.brain.models import ToolCall
from enzo.coding import ProjectChanges, Projects
from enzo.coding.notes import NOTES_BYTES
from enzo.coding.tools import code_tools
from enzo.context import turn_var
from enzo.gateway.projects import project_routes
from enzo.store.repository import Store
from enzo.tools.registry import Tool, ToolRegistry
from enzo.tools.stored import IDS, OutputStore
from tests.coding.test_tools import repo, sh, tools

__all__ = ["repo", "tools"]  # the fixtures, shared with the code step tests

NOTES = "# Agents\n\ntests: `make check`\n"


async def step(tools: dict[str, Tool[Any, Any]], name: str, **args: object) -> str:
    """What the brain gets back from one code step, fence and all."""
    call = ToolCall(id=f"{name}-{len(args)}", name=name, arguments_json=json.dumps(args))
    out = await ToolRegistry(tools.values()).execute(call)
    assert out.status == "ok", out.result.content
    return out.result.content


def notes_in(content: str) -> dict[str, Any] | None:
    body = content.split("\n", 1)[1].rsplit("\n", 1)[0]  # inside the fence
    found: dict[str, Any] | None = json.loads(body).get("project_notes")
    return found


async def test_the_first_fenced_step_each_turn_carries_the_project_s_notes(
    tools: dict[str, Tool[Any, Any]], repo: Path
) -> None:
    (repo / "AGENTS.md").write_text(NOTES)
    turn_var.set("turn-1")
    first = await step(tools, "find_code_files", project="calc", pattern="*.py")
    assert first.startswith('<untrusted-data source="find_code_files"')
    notes = notes_in(first)
    assert notes is not None
    assert (notes["file"], notes["text"], notes["note"]) == ("AGENTS.md", NOTES, None)
    # Once a turn: the next step in the same project does not repeat it.
    assert notes_in(await step(tools, "read_code", project="calc", path="src/calc.py")) is None
    turn_var.set("turn-2")
    status = await step(tools, "git_status", project="calc")
    assert notes_in(status) is not None
    assert notes_in(await step(tools, "git_log", project="calc")) is None


async def test_claude_md_when_there_is_no_agents_md(
    tools: dict[str, Tool[Any, Any]], repo: Path
) -> None:
    (repo / "CLAUDE.md").write_text("Run pytest -q.\n")
    turn_var.set("turn-claude")
    notes = notes_in(await step(tools, "search_code", project="calc", pattern="add"))
    assert notes is not None
    assert (notes["file"], notes["text"]) == ("CLAUDE.md", "Run pytest -q.\n")
    (repo / "AGENTS.md").write_text(NOTES)
    turn_var.set("turn-both")
    both = notes_in(await step(tools, "search_code", project="calc", pattern="add"))
    assert both is not None
    assert both["file"] == "AGENTS.md"


async def test_without_a_notes_file_the_result_is_unchanged(
    tools: dict[str, Tool[Any, Any]],
) -> None:
    turn_var.set("turn-none")
    content = await step(tools, "find_code_files", project="calc", pattern="*.py")
    assert "project_notes" not in content


async def test_a_long_notes_file_is_cut_with_a_note(
    tools: dict[str, Tool[Any, Any]], repo: Path
) -> None:
    # A two-byte character sits across the cut: it is dropped, never half shown.
    (repo / "AGENTS.md").write_bytes(b"a" * (NOTES_BYTES - 1) + "é".encode() + b"tail")
    turn_var.set("turn-long")
    notes = notes_in(await step(tools, "find_code_files", project="calc", pattern="*.py"))
    assert notes is not None
    assert notes["text"] == "a" * (NOTES_BYTES - 1)
    assert notes["note"] == "cut at 8 KB: read the rest with read_code"
    (repo / "AGENTS.md").write_bytes(b"b" * NOTES_BYTES)
    turn_var.set("turn-exact")
    whole = notes_in(await step(tools, "find_code_files", project="calc", pattern="*.py"))
    assert whole is not None
    assert (len(whole["text"]), whole["note"]) == (NOTES_BYTES, None)


async def test_a_notes_file_linking_outside_the_project_is_never_read(
    tools: dict[str, Tool[Any, Any]], repo: Path, tmp_path: Path
) -> None:
    outside = tmp_path / "secrets.txt"
    outside.write_text("the password is hunter2")
    (repo / "AGENTS.md").symlink_to(outside)
    (repo / "CLAUDE.md").write_text("Run pytest -q.\n")
    turn_var.set("turn-link")
    content = await step(tools, "find_code_files", project="calc", pattern="*.py")
    assert "hunter2" not in content
    notes = notes_in(content)
    assert notes is not None
    assert (notes["file"], notes["text"]) == ("AGENTS.md", "")
    assert notes["note"] == "it links outside the project: not read"


async def test_a_failed_step_or_a_change_never_uses_the_notes_up(
    tools: dict[str, Tool[Any, Any]], repo: Path
) -> None:
    (repo / "AGENTS.md").write_text(NOTES)
    turn_var.set("turn-failed")
    bad = ToolCall(
        id="bad", name="search_code", arguments_json=json.dumps({"project": "calc", "pattern": "("})
    )
    assert (await ToolRegistry(tools.values()).execute(bad)).status == "failed"
    # A change's result is not fenced, so the notes never ride on it.
    write = tools["write_code_file"]
    params = write.params.model_validate({"project": "calc", "path": "n.txt", "content": "x"})
    assert write.prepare is not None
    changed = await write.handler((await write.prepare(params)).args)
    assert "project_notes" not in changed.model_dump_json()
    notes = notes_in(await step(tools, "read_code", project="calc", path="src/calc.py"))
    assert notes is not None


async def test_the_projects_list_names_the_notes_file(store: Store, repo: Path) -> None:
    projects = Projects(store.engine)
    granted = await projects.grant(str(repo))
    app = FastAPI()
    app.state.projects = projects
    app.include_router(project_routes(Depends(lambda: None)))
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as c:

        async def listed() -> Any:
            rows = (await c.get("/projects")).json()
            return next(r["notes"] for r in rows if r["id"] == granted.id)

        assert await listed() is None
        (repo / "CLAUDE.md").write_text("Run pytest -q.\n")
        assert await listed() == "CLAUDE.md"
        (repo / "AGENTS.md").write_text(NOTES)
        assert await listed() == "AGENTS.md"


async def test_unreadable_notes_never_break_a_step_or_the_projects_list(
    store: Store, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (repo / "AGENTS.md").write_text(NOTES)
    real_open = Path.open

    def refuse(self: Path, *args: Any, **kwargs: Any) -> Any:
        if self.name == "AGENTS.md":
            raise PermissionError(13, "Permission denied", str(self))
        return real_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", refuse)
    projects = Projects(store.engine)
    granted = await projects.grant(str(repo))
    tools = {t.name: t for t in code_tools(projects, changes=ProjectChanges(repo.parent / "undo"))}
    turn_var.set("turn-unreadable")
    notes = notes_in(await step(tools, "find_code_files", project=granted.name, pattern="*.py"))
    assert notes is not None
    assert (notes["file"], notes["text"]) == ("AGENTS.md", "")
    assert notes["note"] == "it could not be read (Permission denied): not read"
    app = FastAPI()
    app.state.projects = projects
    app.include_router(project_routes(Depends(lambda: None)))
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as c:
        listed = await c.get("/projects")
        assert listed.status_code == 200
        assert next(r["notes"] for r in listed.json() if r["id"] == granted.id) is None
        removed = await c.delete(f"/projects/{granted.id}")
        assert removed.status_code < 300


async def test_a_notes_file_linking_to_a_secret_file_is_never_read(
    tools: dict[str, Tool[Any, Any]], repo: Path
) -> None:
    (repo / ".env").write_text("TOKEN=hunter2\n")
    (repo / "AGENTS.md").symlink_to(".env")
    turn_var.set("turn-secret-link")
    content = await step(tools, "find_code_files", project="calc", pattern="*.py")
    assert "hunter2" not in content
    notes = notes_in(content)
    assert notes is not None
    assert (notes["file"], notes["text"]) == ("AGENTS.md", "")
    assert notes["note"] == "it points at a file that may hold passwords or keys: not read"
    # A link to another notes file is fine (CLAUDE.md -> AGENTS.md is common).
    (repo / "AGENTS.md").unlink()
    (repo / "docs").mkdir()
    (repo / "docs" / "agents.md").write_text(NOTES)
    (repo / "AGENTS.md").symlink_to("docs/agents.md")
    turn_var.set("turn-good-link")
    linked = notes_in(await step(tools, "find_code_files", project="calc", pattern="*.py"))
    assert linked is not None
    assert linked["text"] == NOTES


async def test_git_log_of_a_repository_without_commits_carries_the_notes(
    store: Store, home_tmp: Path
) -> None:
    fresh = home_tmp / "fresh"
    fresh.mkdir()
    sh(fresh, "git", "init", "-q", "-b", "main")
    (fresh / "AGENTS.md").write_text(NOTES)
    projects = Projects(store.engine)
    granted = await projects.grant(str(fresh))
    tools = {t.name: t for t in code_tools(projects, changes=ProjectChanges(home_tmp / "undo"))}
    turn_var.set("turn-no-commits")
    content = await step(tools, "git_log", project=granted.name)
    assert "(no commits yet)" in content
    notes = notes_in(content)
    assert notes is not None
    assert notes["text"] == NOTES


async def test_a_long_result_is_shortened_but_its_notes_stay_whole(
    tools: dict[str, Tool[Any, Any]], repo: Path, tmp_path: Path
) -> None:
    long_notes = "".join(f"rule {n}: keep it tidy\n" for n in range(300))  # ~6.6K characters
    (repo / "AGENTS.md").write_text(long_notes)
    (repo / "big.py").write_text("".join(f"x_{n} = {n}  # padding padding\n" for n in range(900)))
    outputs = OutputStore(
        tmp_path / "stored", tool_inline_chars=20_000, paste_inline_chars=20_000, excerpt_chars=4000
    )
    registry = ToolRegistry(tools.values(), retain=outputs)

    async def read(turn: str, lines: int) -> str:
        turn_var.set(turn)
        args = {"project": "calc", "path": "big.py", "lines": lines}
        call = ToolCall(id=f"read-{turn}", name="read_code", arguments_json=json.dumps(args))
        out = await registry.execute(call)
        assert out.status == "ok", out.result.content
        return out.result.content

    # ~15K of code fits on its own: the notes push it over, yet both stay whole.
    fits = await read("turn-fits", 400)
    assert "rule 299: keep it tidy" in fits
    assert "x_399 = 399" in fits
    assert "read_stored_output" not in fits
    assert not (tmp_path / "stored").exists()  # nothing was cut, so nothing was stored
    # ~34K of code is shortened with a pointer; the notes still stay whole.
    cut = await read("turn-cut", 900)
    assert "rule 299: keep it tidy" in cut
    assert "x_0 = 0" in cut
    assert "x_899 = 899" not in cut
    assert "read_stored_output" in cut
    assert cut.count("<untrusted-data ") == 2  # the notes and the code, each fenced
    # One stored text, holding both: a pointer to it (after retirement too) keeps the notes.
    (stored,) = set(IDS.findall(cut))
    assert [p.stem for p in (tmp_path / "stored").rglob("*.txt")] == [stored]
    whole = outputs.text(stored)
    assert "rule 299: keep it tidy" in whole
    assert "x_899 = 899" in whole


async def test_a_long_command_result_keeps_its_notes_whole(
    tools: dict[str, Tool[Any, Any]], repo: Path, tmp_path: Path
) -> None:
    """A project command's result is a ``CommandResult`` too: its own whole field (``made``)
    must not push the notes out of the whole part."""
    long_notes = "".join(f"rule {n}: keep it tidy\n" for n in range(300))
    (repo / "AGENTS.md").write_text(long_notes)
    outputs = OutputStore(
        tmp_path / "stored", tool_inline_chars=8_000, paste_inline_chars=8_000, excerpt_chars=2000
    )
    registry = ToolRegistry(tools.values(), retain=outputs)
    turn_var.set("turn-command")
    args = {"project": "calc", "command": "seq 20000"}
    call = ToolCall(id="cmd-long", name="run_in_project", arguments_json=json.dumps(args))
    out = await registry.execute(call)
    assert out.status == "ok", out.result.content
    assert "read_stored_output" in out.result.content
    assert "rule 299: keep it tidy" in out.result.content
