"""A project's own notes for agents (EZ-11, ADR 0041): AGENTS.md (else CLAUDE.md) goes, fenced,
with the first fenced code step in that project each turn."""

import json
from pathlib import Path
from typing import Any

import httpx2
from fastapi import Depends, FastAPI

from enzo.brain.models import ToolCall
from enzo.coding import Projects
from enzo.coding.notes import NOTES_BYTES
from enzo.context import turn_var
from enzo.gateway.projects import project_routes
from enzo.store.repository import Store
from enzo.tools.registry import Tool, ToolRegistry
from tests.coding.test_tools import repo, tools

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
