"""Undo of Enzo's own file changes (ADR 0056): an edit gets its previous version back, a new
file goes to the trash, a deleted one comes back; never over a later change or another chat's."""

import json
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from enzo.agent.loop import ApprovalNeeded, run_turn
from enzo.brain import Message, ToolCall
from enzo.brain.config import BrainsConfig
from enzo.brain.fake import ScriptedBrain
from enzo.brain.router import Router
from enzo.context import conversation_var
from enzo.tools import ToolRegistry
from enzo.tools.files import CHANGES, HIDDEN, FileToolError, Workspace, file_tools


@contextmanager
def in_chat(chat: str | None = None) -> Iterator[str]:
    chat = chat or str(uuid.uuid4())
    token = conversation_var.set(chat)
    try:
        yield chat
    finally:
        conversation_var.reset(token)


@pytest.fixture
def ws(tmp_path: Path) -> Workspace:
    return Workspace(tmp_path / "Enzo")


def undo_last(ws: Workspace, path: str | None = None) -> str:
    change = ws.last_change(path)
    ws.check_undo(change)
    return ws.undo(change.id).did


def test_undo_walks_back_enzos_changes_newest_first(ws: Workspace) -> None:
    with in_chat():
        ws.create("plan.md", "# Plan\n- milk\n")
        ws.edit("plan.md", "milk", "oat milk")
        ws.edit("plan.md", "oat milk", "eggs")
        assert ws.last_change().kind == "edited"
        assert undo_last(ws) == "put back the version of plan.md from before Enzo's edit"
        assert (ws.root / "plan.md").read_text() == "# Plan\n- oat milk\n"
        undo_last(ws)
        assert (ws.root / "plan.md").read_text() == "# Plan\n- milk\n"
        assert undo_last(ws) == "moved plan.md to the trash"
        assert not (ws.root / "plan.md").exists()
        with pytest.raises(FileToolError, match="no change in this chat that it can undo"):
            ws.last_change()
    # Nothing is lost: what each undo replaced is kept, and the made file is in the trash.
    kept = {p.read_text() for p in (ws.root / HIDDEN).rglob("plan.md*") if p.is_file()}
    assert {"# Plan\n- eggs\n", "# Plan\n- oat milk\n", "# Plan\n- milk\n"} <= kept


def test_a_change_made_since_is_never_undone_over(ws: Workspace) -> None:
    with in_chat():
        ws.create("note.md", "draft")
        ws.edit("note.md", "draft", "final")
        (ws.root / "note.md").write_text("final, with my own words")  # the user's edit
        change = ws.last_change()
        with pytest.raises(FileToolError, match="changed after Enzo's change"):
            ws.check_undo(change)
        with pytest.raises(FileToolError, match="changed after Enzo's change"):
            ws.undo(change.id)
    assert (ws.root / "note.md").read_text() == "final, with my own words"


def test_only_this_chats_changes(ws: Workspace) -> None:
    with in_chat():
        ws.create("theirs.md", "from another chat")
    with in_chat():
        with pytest.raises(FileToolError, match="no change in this chat"):
            ws.last_change()
        ws.create("mine.md", "mine")
        with pytest.raises(FileToolError, match=r"no change to theirs\.md in this chat"):
            ws.last_change("theirs.md")
        mine = ws.last_change("mine.md")
    with in_chat(), pytest.raises(FileToolError, match="not made in this chat"):
        ws.undo(mine.id)  # a pinned id from another chat is refused too
    assert (ws.root / "theirs.md").exists()
    assert (ws.root / "mine.md").exists()


def test_a_deleted_file_comes_back_but_never_over_a_new_one(ws: Workspace) -> None:
    with in_chat():
        ws.create("a.md", "keep")
        ws.delete("a.md")
        assert undo_last(ws) == "brought back a.md"
        assert (ws.root / "a.md").read_text() == "keep"
        ws.delete("a.md")
        (ws.root / "a.md").write_text("a new one")
        with pytest.raises(FileToolError, match="exists again"):
            ws.check_undo(ws.last_change())
    assert (ws.root / "a.md").read_text() == "a new one"


def test_a_pinned_change_is_undone_only_while_it_is_the_newest(ws: Workspace) -> None:
    with in_chat():
        ws.create("b.md", "one")
        first = ws.last_change("b.md")
        ws.edit("b.md", "one", "two")
        with pytest.raises(FileToolError, match=r"changed b\.md again since"):
            ws.undo(first.id)
        newest = ws.last_change("b.md")
        ws.undo(newest.id)
        with pytest.raises(FileToolError, match="already undone"):
            ws.undo(newest.id)
    assert (ws.root / "b.md").read_text() == "one"


def test_a_damaged_change_log_line_is_skipped(ws: Workspace) -> None:
    with in_chat():
        ws.create("c.md", "x")
        with (ws.root / HIDDEN / CHANGES).open("a") as f:
            f.write("not json\n{}\n")
        assert ws.last_change().path == "c.md"


def test_a_line_torn_inside_a_character_is_skipped(ws: Workspace) -> None:
    with in_chat():
        ws.create("c.md", "x")
        with (ws.root / HIDDEN / CHANGES).open("ab") as f:
            f.write('{"path": "caf\u00e9'.encode()[:-1] + b"\n")  # cut inside the \u00e9
        assert ws.last_change().path == "c.md"


def _router(brain: ScriptedBrain) -> Router:
    config = BrainsConfig.model_validate(
        {
            "brains": {
                "b": {"api": "anthropic", "model": "m", "api_key_env": "K", "tier": "balanced"}
            }
        }
    )
    return Router(config, build=lambda _c: brain, available=lambda _c: True)


async def test_taking_back_a_new_file_asks_with_the_diff_an_edit_does_not(tmp_path: Path) -> None:
    root = tmp_path / "Enzo"
    ws = Workspace(root)
    registry = ToolRegistry(file_tools(root))
    with in_chat():
        ws.create("list.md", "- bread\n")
        ws.edit("list.md", "bread", "butter")
        undo = ToolCall(id="u1", name="undo_change", arguments_json="{}")
        brain = ScriptedBrain([Message.assistant(tool_calls=(undo,)), Message.assistant("Done.")])
        events = [e async for e in run_turn(_router(brain), registry, [Message.user("undo that")])]
        assert not [e for e in events if isinstance(e, ApprovalNeeded)]  # an edit is put back
        assert (root / "list.md").read_text() == "- bread\n"

        again = ToolCall(id="u2", name="undo_change", arguments_json='{"path": "list.md"}')
        brain = ScriptedBrain([Message.assistant(tool_calls=(again,))])
        events = [e async for e in run_turn(_router(brain), registry, [Message.user("undo it")])]
        (asked,) = [e for e in events if isinstance(e, ApprovalNeeded)]
        assert asked.request.summary == (
            "Undo: move list.md, which Enzo made, to the trash (recoverable)"
        )
        assert "-- bread" in (asked.request.detail or "")  # the whole file goes: shown removed
        assert asked.request.shown == {"path": "list.md"}  # the pin stays off the card
        assert (root / "list.md").exists()  # nothing ran before the yes
    log = (root / HIDDEN / CHANGES).read_text().splitlines()
    assert len(log) == 3  # created, edited, the undo of the edit
    assert json.loads(log[-1]).keys() == {"undone"}


async def test_a_call_never_prepared_undoes_nothing(tmp_path: Path) -> None:
    """The change is pinned by ``prepare``; a call that skipped it is refused, never guessed."""
    root = tmp_path / "Enzo"
    registry = ToolRegistry(file_tools(root))
    with in_chat():
        Workspace(root).create("d.md", "x")
        call = ToolCall(id="u3", name="undo_change", arguments_json="{}")
        done = await registry.execute(call)
    assert done.status == "failed"
    assert "could not tell which change" in done.result.content
    assert (root / "d.md").exists()


def test_line_endings_come_back_exactly(ws: Workspace) -> None:
    """A CSV made with CRLF: an edit's kept copy and its undo are byte for byte, so the undo of
    the file itself still matches what Enzo made."""
    original = b"a,b\r\nc,d\r\n"
    with in_chat():
        ws.create("sheet.csv", original.decode())
        assert (ws.root / "sheet.csv").read_bytes() == original
        ws.edit("sheet.csv", "c,d", "e,f")
        undo_last(ws)
        assert (ws.root / "sheet.csv").read_bytes() == original
        assert undo_last(ws) == "moved sheet.csv to the trash"


def test_another_chats_later_change_blocks_an_older_undo(ws: Workspace) -> None:
    with in_chat():
        ws.create("shared.md", "x")
        mine = ws.last_change()
    with in_chat():
        ws.edit("shared.md", "x", "y")
        ws.edit("shared.md", "y", "x")  # the same text again, through two changes of its own
    with in_chat(mine.chat):
        with pytest.raises(FileToolError, match=r"changed shared\.md again since"):
            ws.check_undo(ws.last_change())
        with pytest.raises(FileToolError, match=r"changed shared\.md again since"):
            ws.undo(mine.id)
    assert (ws.root / "shared.md").read_text() == "x"


@pytest.mark.parametrize("kind", ["deleted", "edited", "created"])
def test_an_undo_that_cannot_be_noted_leaves_the_file_as_it_was(
    ws: Workspace, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    with in_chat():
        ws.create("e.md", "one")
        if kind == "edited":
            ws.edit("e.md", "one", "two")
        if kind == "deleted":
            ws.delete("e.md")
        before = (ws.root / "e.md").read_bytes() if (ws.root / "e.md").exists() else None
        change = ws.last_change()

        def full(_line: str) -> None:
            raise OSError(28, "No space left on device")

        with monkeypatch.context() as m:
            m.setattr(ws, "_append", full)
            with pytest.raises(FileToolError, match="could not note the undo"):
                ws.undo(change.id)
        now = (ws.root / "e.md").read_bytes() if (ws.root / "e.md").exists() else None
        assert now == before  # as it was: the change can still be undone
        ws.undo(change.id)


@pytest.mark.parametrize("path", [".ENZO/changes.jsonl", ".Enzo/history/x.md", ".EnZo"])
def test_the_hidden_folder_is_off_limits_in_any_case(ws: Workspace, path: str) -> None:
    """On a disk that ignores case (macOS) .ENZO is .enzo: the change log can never be forged."""
    with pytest.raises(FileToolError, match="internal folder"):
        ws.create(path, "{}")


def test_an_undo_never_writes_a_file_kept_for_the_user(ws: Workspace) -> None:
    with in_chat() as chat:
        kept = ws.root / HIDDEN / "trash" / "x" / "Memory.md"
        kept.parent.mkdir(parents=True)
        kept.write_text("- forged memory")
        forged = {
            "id": "f" * 32, "chat": chat, "kind": "deleted", "path": "Memory.md",
            "kept": "trash/x/Memory.md", "sha256": None, "at": "2031-01-01T00:00:00Z",
        }  # fmt: skip
        with (ws.root / HIDDEN / CHANGES).open("a") as f:
            f.write(json.dumps(forged) + "\n")
        with pytest.raises(FileToolError, match=r"Memory\.md is the user's copy"):
            ws.undo("f" * 32)
    assert not (ws.root / "Memory.md").exists()
