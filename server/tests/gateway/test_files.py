"""Files go with the reply that made them (spec §3 step 7, §10.3, §10.4; ADR 0038)."""

import json
from pathlib import Path

from enzo.agent.delivery import Delivery
from enzo.agent.service import ConversationService
from enzo.brain import Message, TextPart, ToolCall
from enzo.brain.config import BrainConfig
from enzo.brain.fake import ScriptedBrain
from enzo.brain.models import ToolResult
from enzo.brain.provider import BrainProvider
from enzo.brain.router import Router
from enzo.store.repository import Store
from enzo.tools.files import file_tools
from enzo.tools.registry import ToolRegistry
from tests.gateway.test_api import client, config, events, new_conversation


def call(cid: str, name: str, **args: str) -> ToolCall:
    return ToolCall(id=cid, name=name, arguments_json=json.dumps(args))


def reply(*calls: ToolCall) -> Message:
    return Message(role="assistant", parts=calls)


def service(store: Store, brain: ScriptedBrain, folder: Path) -> ConversationService:
    def build(_c: BrainConfig) -> BrainProvider:
        return brain

    router = Router(config(), build=build, available=lambda _c: True)
    registry = ToolRegistry(file_tools(folder))
    return ConversationService(store, router, registry, workspace=folder)


async def test_a_file_made_in_a_reply_arrives_with_it_and_can_be_saved(
    store: Store, tmp_path: Path
) -> None:
    brain = ScriptedBrain(
        [
            reply(call("c1", "create_file", path="notes/plan.md", content="# Plan\n- one\n")),
            Message.assistant("Your plan is ready."),
            Message.assistant("Nothing new here."),
        ]
    )
    async with client(service(store, brain, tmp_path)) as c:
        cid = await new_conversation(c)
        r = await c.post(f"/conversations/{cid}/turns", json={"message": "write my plan"})
        done = events(r.text)[-1]
        assert done[0] == "done"
        assert done[1]["text"] == "Your plan is ready."
        [file] = done[1]["files"]
        assert file["path"] == "notes/plan.md"
        assert file["name"] == "plan.md"
        assert file["bytes"] == len("# Plan\n- one\n")
        assert file["media_type"] == "text/markdown"
        # The next reply made nothing, so it carries nothing.
        r = await c.post(f"/conversations/{cid}/turns", json={"message": "thanks"})
        assert events(r.text)[-1][1]["files"] == []
        # A reopened chat shows the file on the same reply, not on the later one.
        shown = (await c.get(f"/conversations/{cid}/messages")).json()
        carriers = [(m["parts"][-1].get("text"), m["files"]) for m in shown if "files" in m]
        assert carriers == [("Your plan is ready.", [file])]
        # And the app can save it.
        got = await c.get("/files/notes/plan.md")
        assert got.status_code == 200
        assert got.content == b"# Plan\n- one\n"
        assert got.headers["content-disposition"].startswith("attachment")
        assert got.headers["x-content-type-options"] == "nosniff"


async def test_only_files_inside_the_enzo_folder_are_served(store: Store, tmp_path: Path) -> None:
    folder = tmp_path / "Enzo"
    (folder / ".enzo" / "history").mkdir(parents=True)
    (folder / ".enzo" / "history" / "a.md.1").write_text("old")
    (tmp_path / "secret.txt").write_text("not yours")
    (folder / "real.txt").write_text("yes")
    async with client(service(store, ScriptedBrain([]), folder)) as c:
        assert (await c.get("/files/real.txt")).status_code == 200
        for bad in ("../secret.txt", "%2E%2E/secret.txt", ".enzo/history/a.md.1", "missing.md"):
            assert (await c.get(f"/files/{bad}")).status_code == 404, bad
        # A folder is not a file, and a link that leads out is refused.
        (folder / "sub").mkdir()
        assert (await c.get("/files/sub")).status_code == 404
        (folder / "link.txt").symlink_to(tmp_path / "secret.txt")
        assert (await c.get("/files/link.txt")).status_code == 404


async def test_files_wait_for_the_reply_that_ends_the_turn(store: Store, tmp_path: Path) -> None:
    """A turn waiting for a yes is not over: its files arrive once, with the final reply."""
    (tmp_path / "old.md").write_text("old")
    brain = ScriptedBrain(
        [
            reply(call("c1", "create_file", path="new.md", content="new")),
            reply(call("c2", "delete_file", path="old.md")),
            Message.assistant("Made new.md and removed old.md."),
        ]
    )
    async with client(service(store, brain, tmp_path)) as c:
        cid = await new_conversation(c)
        r = await c.post(f"/conversations/{cid}/turns", json={"message": "swap them"})
        kind, waiting = events(r.text)[-1]
        assert (tmp_path / "new.md").exists()  # made before the step that asks
        assert (kind, waiting["stop"], waiting["files"]) == ("done", "approval_pending", [])
        approval = next(d for k, d in events(r.text) if k == "approval_needed")
        await c.post(f"/conversations/{cid}/approvals/{approval['id']}", json={"approved": True})
        r = await c.post(f"/conversations/{cid}/resume")
        done = events(r.text)[-1][1]
        assert done["stop"] == "final_answer"
        assert [f["path"] for f in done["files"]] == ["new.md"]


def test_failed_or_undone_writes_are_not_delivered(tmp_path: Path) -> None:
    registry = ToolRegistry(file_tools(tmp_path))
    delivery = Delivery(registry, tmp_path)
    (tmp_path / "kept.md").write_text("k")
    (tmp_path / "theirs.md").write_text("made last week")
    made = call("a", "create_file", path="kept.md", content="k")
    failed = call("b", "create_file", path="theirs.md", content="x")  # exists: refused
    gone = call("c", "edit_file", path="gone.md", old_text="a", new_text="b")
    other = call("d", "list_files")
    turn = [
        Message.user("make files"),
        Message(role="assistant", parts=(TextPart(text="On it."), made, failed, gone, other, made)),
        Message(
            role="tool",
            parts=(
                ToolResult(call_id="a", name="create_file", content="{}"),
                ToolResult(call_id="b", name="create_file", content="err", is_error=True),
                ToolResult(call_id="c", name="edit_file", content="{}"),
                ToolResult(call_id="d", name="list_files", content="{}"),
            ),
        ),
        Message(role="assistant", parts=(TextPart(text="Done."),)),
    ]
    files = delivery.of_turn(turn)
    # Made and still there: once; a failed write (even to a file that exists), a deleted file
    # and a read are not files this turn made.
    assert [f.path for f in files] == ["kept.md"]
    # They go with the turn's last words, and earlier turns' files stay with their replies.
    later = [*turn, Message.user("hi"), Message.assistant("hello")]
    assert delivery.of_turn(later) == []
    assert delivery.per_message(later) == {3: files}
