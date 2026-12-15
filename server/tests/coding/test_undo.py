"""Undo of Enzo's changes in a code project (ADR 0056 #10, EZ-19)."""

import contextlib
import os
import subprocess
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from enzo.coding import Project, ProjectChanges, ProjectError, Projects, code_tools
from enzo.context import conversation_var
from enzo.store.repository import Store
from enzo.tools.registry import AlwaysAsks, Tool

CRLF = b"def add(a, b):\r\n    return a - b\r\n"


@contextlib.contextmanager
def in_chat(chat: str | None = None) -> Iterator[str]:
    chat = chat or str(uuid.uuid4())
    token = conversation_var.set(chat)
    try:
        yield chat
    finally:
        conversation_var.reset(token)


def sh(root: Path, *args: str) -> str:
    return subprocess.run(  # noqa: S603 - the test's own commands
        args, cwd=root, check=True, capture_output=True, text=True
    ).stdout


@pytest.fixture
def repo(home_tmp: Path) -> Path:
    root = home_tmp / "calc"
    (root / "src").mkdir(parents=True)
    (root / "src" / "calc.py").write_bytes(CRLF)
    (root / "run.sh").write_text("echo hi\n")
    (root / "run.sh").chmod(0o755)
    sh(root, "git", "init", "-q", "-b", "main")
    sh(root, "git", "config", "user.email", "t@example.com")
    sh(root, "git", "config", "user.name", "Test")
    sh(root, "git", "add", ".")
    sh(root, "git", "commit", "-q", "-m", "first")
    return root


@pytest.fixture
async def tools(store: Store, repo: Path, home_tmp: Path) -> dict[str, Tool[Any, Any]]:
    projects = Projects(store.engine)
    await projects.grant(str(repo))
    changes = ProjectChanges(home_tmp / "enzo-data" / "projects")
    return {t.name: t for t in code_tools(projects, changes=changes)}


async def run(t: Tool[Any, Any], **args: object) -> Any:
    """Prepare (as the loop does before asking) then run."""
    params = t.params.model_validate(args)
    if t.prepare is not None:
        params = (await t.prepare(params)).args
    return await t.handler(params)


async def prepared(t: Tool[Any, Any], **args: object) -> Any:
    assert t.prepare is not None
    return await t.prepare(t.params.model_validate(args))


def tree(root: Path) -> dict[str, bytes]:
    """Every file in the project outside .git, with its bytes."""
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in root.rglob("*")
        if p.is_file() and ".git" not in p.relative_to(root).parts
    }


async def edit(
    tools: dict[str, Tool[Any, Any]], old: str, new: str, path: str = "src/calc.py"
) -> None:
    await run(tools["edit_code"], project="calc", path=path, old_text=old, new_text=new)


async def test_an_edit_is_undone_byte_for_byte_and_nothing_else_lands_in_the_project(
    tools: dict[str, Tool[Any, Any]], repo: Path, home_tmp: Path
) -> None:
    before = tree(repo)
    with in_chat():
        await edit(tools, "a - b", "a + b")
        assert (repo / "src" / "calc.py").read_bytes() == CRLF.replace(b"a - b", b"a + b")
        assert tree(repo).keys() == before.keys()  # the log and the copy live outside
        card = await prepared(tools["undo_code_change"], project="calc")
        assert "-    return a + b" in card.detail
        assert "+    return a - b" in card.detail
        assert card.session is None  # an undo asks with its diff every time (ADR 0056 #10)
        done = await run(tools["undo_code_change"], project="calc")
    assert done.path == "src/calc.py"
    assert "put back" in done.did
    assert tree(repo) == before  # CRLF and all
    assert sh(repo, "git", "status", "--porcelain") == ""
    assert (home_tmp / "enzo-data" / "projects").is_dir()


async def test_a_new_file_is_moved_out_and_a_whole_rewrite_keeps_the_mode(
    tools: dict[str, Tool[Any, Any]], repo: Path
) -> None:
    with in_chat():
        await run(tools["write_code_file"], project="calc", path="src/new.py", content="x = 1\n")
        card = await prepared(tools["undo_code_change"], project="calc")
        assert isinstance(card.session, AlwaysAsks)  # removing a file asks every time
        done = await run(tools["undo_code_change"], project="calc")
        assert "out of calc" in done.did
        assert not (repo / "src" / "new.py").exists()
        await run(tools["write_code_file"], project="calc", path="run.sh", content="echo bye\n")
        await run(tools["undo_code_change"], project="calc", path="run.sh")
    assert (repo / "run.sh").read_text() == "echo hi\n"
    assert os.stat(repo / "run.sh").st_mode & 0o777 == 0o755


async def test_an_undo_after_the_user_edited_the_file_is_refused(
    tools: dict[str, Tool[Any, Any]], repo: Path
) -> None:
    with in_chat():
        await edit(tools, "a - b", "a + b")
        (repo / "src" / "calc.py").write_bytes(b"mine\n")
        with pytest.raises(ProjectError, match="changed after Enzo's change"):
            await prepared(tools["undo_code_change"], project="calc")
    assert (repo / "src" / "calc.py").read_bytes() == b"mine\n"


async def test_each_ask_walks_further_back_and_never_past_this_chat(
    tools: dict[str, Tool[Any, Any]], repo: Path
) -> None:
    with in_chat():
        await edit(tools, "a - b", "a + b")
        await edit(tools, "a + b", "b + a")
        await run(tools["undo_code_change"], project="calc")
        assert b"a + b" in (repo / "src" / "calc.py").read_bytes()
        await run(tools["undo_code_change"], project="calc")
        assert (repo / "src" / "calc.py").read_bytes() == CRLF
        with pytest.raises(ProjectError, match="no change"):
            await prepared(tools["undo_code_change"], project="calc")
    with in_chat(), pytest.raises(ProjectError, match="no change in calc"):
        await prepared(tools["undo_code_change"], project="calc")


async def test_a_later_change_from_another_chat_blocks_an_older_undo(
    tools: dict[str, Tool[Any, Any]], repo: Path
) -> None:
    with in_chat() as first:
        await edit(tools, "a - b", "a + b")
        card = await prepared(tools["undo_code_change"], project="calc")
    with in_chat():
        # Leaves the same bytes Enzo's first change left: still a later change.
        await edit(tools, "a + b", "a * b")
        await edit(tools, "a * b", "a + b")
    with in_chat(first), pytest.raises(ProjectError, match="again since"):
        await tools["undo_code_change"].handler(card.args)
    assert b"a + b" in (repo / "src" / "calc.py").read_bytes()


async def test_an_unpinned_or_repeated_undo_is_refused(
    tools: dict[str, Tool[Any, Any]], repo: Path
) -> None:
    undo = tools["undo_code_change"]
    with in_chat():
        await edit(tools, "a - b", "a + b")
        with pytest.raises(ProjectError, match="which change"):
            await undo.handler(undo.params.model_validate({"project": "calc"}))
        card = await prepared(undo, project="calc")
        await undo.handler(card.args)
        with pytest.raises(ProjectError, match="already undone"):
            await undo.handler(card.args)
    assert (repo / "src" / "calc.py").read_bytes() == CRLF


async def test_a_failed_note_puts_the_file_back(
    tools: dict[str, Tool[Any, Any]], repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with in_chat():
        await edit(tools, "a - b", "a + b")
        edited = (repo / "src" / "calc.py").read_bytes()
        card = await prepared(tools["undo_code_change"], project="calc")

        def full(*_: object) -> None:
            raise OSError(28, "No space left on device")

        monkeypatch.setattr(ProjectChanges, "_append", full)
        with pytest.raises(ProjectError, match="is as it was"):
            await tools["undo_code_change"].handler(card.args)
    assert (repo / "src" / "calc.py").read_bytes() == edited


async def test_another_chat_cannot_run_this_chats_undo(
    tools: dict[str, Tool[Any, Any]], repo: Path
) -> None:
    with in_chat():
        await edit(tools, "a - b", "a + b")
        card = await prepared(tools["undo_code_change"], project="calc")
    with in_chat(), pytest.raises(ProjectError, match="not made in this chat"):
        await tools["undo_code_change"].handler(card.args)
    with in_chat(), pytest.raises(ProjectError, match="no change in calc"):
        await prepared(tools["undo_code_change"], project="calc")  # nothing of its own to undo
    assert b"a + b" in (repo / "src" / "calc.py").read_bytes()


async def test_a_log_never_applies_to_another_folder_with_the_same_project_id(
    store: Store, repo: Path, home_tmp: Path
) -> None:
    projects = Projects(store.engine)
    granted = await projects.grant(str(repo))
    changes = ProjectChanges(home_tmp / "logs")
    tools = {t.name: t for t in code_tools(projects, changes=changes)}
    with in_chat():
        await edit(tools, "a - b", "a + b")
        assert changes.last(granted).path == "src/calc.py"
        moved = Project(id=granted.id, name=granted.name, path=home_tmp / "other")
        with pytest.raises(ProjectError, match="no change"):
            changes.last(moved)


async def test_undo_never_acts_through_a_link_the_user_made(
    tools: dict[str, Tool[Any, Any]], repo: Path
) -> None:
    with in_chat():
        await run(tools["write_code_file"], project="calc", path="config.local", content="a=1\n")
        (repo / "config.local").rename(repo / "config.defaults")
        (repo / "config.local").symlink_to(repo / "config.defaults")
        with pytest.raises(ProjectError, match="now a link"):
            await prepared(tools["undo_code_change"], project="calc")
    assert (repo / "config.defaults").read_text() == "a=1\n"  # Devin, #155


@pytest.mark.parametrize("made", [False, True])
async def test_a_change_that_cannot_be_noted_is_put_back(
    tools: dict[str, Tool[Any, Any]], repo: Path, monkeypatch: pytest.MonkeyPatch, made: bool
) -> None:
    def full(*_: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(ProjectChanges, "_append", full)
    step: dict[str, object] = (
        {"name": "write_code_file", "path": "new.py", "content": "x\n"}
        if made
        else {"name": "edit_code", "path": "src/calc.py", "old_text": "a - b", "new_text": "a + b"}
    )
    name = str(step.pop("name"))
    with in_chat(), pytest.raises(ProjectError, match="is as it was"):
        await run(tools[name], project="calc", **step)
    assert not (repo / "new.py").exists()
    assert (repo / "src" / "calc.py").read_bytes() == CRLF  # Devin, #155


async def test_a_line_cut_short_never_spoils_the_next_one(
    tools: dict[str, Tool[Any, Any]], repo: Path, home_tmp: Path
) -> None:
    with in_chat():
        await edit(tools, "a - b", "a + b")
        log = next((home_tmp / "enzo-data" / "projects").glob("*/changes.jsonl"))
        with log.open("a") as f:
            f.write('{"id": "torn')  # the disk filled mid-line
        await edit(tools, "a + b", "b + a")
        await run(tools["undo_code_change"], project="calc")
        await run(tools["undo_code_change"], project="calc")
    assert (repo / "src" / "calc.py").read_bytes() == CRLF


async def test_a_file_named_by_its_full_path_is_found(
    tools: dict[str, Tool[Any, Any]], repo: Path
) -> None:
    with in_chat():
        await edit(tools, "a - b", "a + b")
        await run(tools["undo_code_change"], project="calc", path=str(repo / "src" / "calc.py"))
    assert (repo / "src" / "calc.py").read_bytes() == CRLF


async def test_the_log_and_copies_are_private(
    tools: dict[str, Tool[Any, Any]], home_tmp: Path
) -> None:
    with in_chat():
        await edit(tools, "a - b", "a + b")
    base = home_tmp / "enzo-data" / "projects"
    area = next(base.iterdir())
    assert base.stat().st_mode & 0o777 == 0o700
    assert area.stat().st_mode & 0o777 == 0o700
    assert (area / "history").stat().st_mode & 0o777 == 0o700
    for f in [area / "changes.jsonl", *(area / "history").iterdir()]:
        assert f.stat().st_mode & 0o777 == 0o600, f


async def test_a_line_torn_inside_a_character_never_spoils_the_log(
    tools: dict[str, Tool[Any, Any]], repo: Path, home_tmp: Path
) -> None:
    with in_chat():
        await edit(tools, "a - b", "a + b")
        log = next((home_tmp / "enzo-data" / "projects").glob("*/changes.jsonl"))
        with log.open("ab") as f:
            f.write('{"path": "caf\u00e9'.encode()[:-1])  # the disk filled inside the \u00e9
        await edit(tools, "a + b", "b + a")
        await run(tools["undo_code_change"], project="calc")
        await run(tools["undo_code_change"], project="calc")
    assert (repo / "src" / "calc.py").read_bytes() == CRLF


async def test_a_name_with_spaces_at_its_ends_is_the_file_changed(
    tools: dict[str, Tool[Any, Any]], repo: Path
) -> None:
    (repo / " calc.py").write_text("x = 1\n")
    (repo / "calc.py ").write_text("x = 1\n")
    with in_chat():
        for name in (" calc.py", "calc.py "):
            await edit(tools, "x = 1", "x = 2", path=str(repo / name))
            assert (repo / name).read_text() == "x = 2\n"
            assert not (repo / "calc.py").exists()  # never the file without the spaces
            await run(tools["undo_code_change"], project="calc", path=str(repo / name))
            assert (repo / name).read_text() == "x = 1\n"


async def test_a_later_change_through_a_nested_project_blocks_an_older_undo(
    tools: dict[str, Tool[Any, Any]], repo: Path, store: Store
) -> None:
    inner = await Projects(store.engine).grant(str(repo / "src"))
    with in_chat() as first:
        await edit(tools, "a - b", "a + b")
        card = await prepared(tools["undo_code_change"], project="calc")
    with in_chat():
        # The same file through the other grant, ending with the bytes the first change left.
        for old, new in (("a + b", "a * b"), ("a * b", "a + b")):
            await run(
                tools["edit_code"],
                project=str(inner.id),
                path="calc.py",
                old_text=old,
                new_text=new,
            )
    with in_chat(first), pytest.raises(ProjectError, match="again since"):
        await tools["undo_code_change"].handler(card.args)
    assert b"a + b" in (repo / "src" / "calc.py").read_bytes()


async def test_an_older_or_undone_change_through_a_nested_project_never_blocks_an_undo(
    tools: dict[str, Tool[Any, Any]], repo: Path, store: Store
) -> None:
    inner = str((await Projects(store.engine).grant(str(repo / "src"))).id)

    async def through_inner(old: str, new: str) -> None:
        await run(tools["edit_code"], project=inner, path="calc.py", old_text=old, new_text=new)

    with in_chat() as other:
        await through_inner("a - b", "a * b")  # before this chat's change: not a later one
    with in_chat() as first:
        await edit(tools, "a * b", "a + b")
    with in_chat(other):
        await through_inner("a + b", "b + a")
        await run(tools["undo_code_change"], project=inner)  # undone: nothing of it is left
    with in_chat(first):
        await run(tools["undo_code_change"], project="calc")
    assert b"a * b" in (repo / "src" / "calc.py").read_bytes()
