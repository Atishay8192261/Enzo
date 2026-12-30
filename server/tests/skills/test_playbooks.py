"""The user's own playbooks (ADR 0050): override the built-ins by name, saved only through a card
with the exact file, and out of reach of Enzo's file tools and commands."""

import json
import stat
from pathlib import Path

import pytest

from enzo.agent.loop import ApprovalNeeded, SessionApproved
from enzo.brain import Message, ToolCall
from enzo.brain.fake import ScriptedBrain
from enzo.documents.tools import document_tools
from enzo.skills import CHECK_HEADING, SkillError, builtin_skills, skill_tools
from enzo.skills.user import PlaybookError, Playbooks, builtin_text, digest, playbook_tools
from enzo.tools import ToolRegistry
from enzo.tools.files import file_tools
from enzo.tools.shell import shell_tools
from tests.agent.test_loop import run

DIGEST = """title: Weekly inbox digest
when: the user asks for a summary of the week's email
---
## Steps
1. Search the inbox for the last 7 days.
2. Group by sender.

## Check before saying it is done
- Every thread from the week is counted.

## Present
- A short list, newest first.
"""


def setup(tmp_path: Path) -> tuple[Playbooks, ToolRegistry]:
    books = Playbooks(tmp_path / "config" / "skills")
    registry = ToolRegistry([*skill_tools()])
    registry.register(playbook_tools(books, registry)[0])
    return books, registry


def save(cid: str, name: str, content: str) -> ToolCall:
    args = json.dumps({"name": name, "content": content})
    return ToolCall(id=cid, name="save_playbook", arguments_json=args)


def use(cid: str, name: str) -> ToolCall:
    return ToolCall(id=cid, name="use_skill", arguments_json=json.dumps({"name": name}))


def test_every_install_starts_clean(tmp_path: Path) -> None:
    books, registry = setup(tmp_path)
    assert not books.folder.exists()
    assert [e.source for e in books.entries()] == ["built-in"] * len(builtin_skills())
    assert books.skills() == builtin_skills()
    assert books.refresh(registry)  # the first look offers what there is
    assert not books.refresh(registry)  # and nothing changed since


async def test_a_users_file_overrides_the_builtin_of_the_same_name(tmp_path: Path) -> None:
    books, registry = setup(tmp_path)
    books.folder.mkdir(parents=True)
    mine = builtin_text("fix-code").replace("## Steps\n", "## Steps\n0. Run the linter first.\n")
    (books.folder / "fix-code.md").write_text(mine)
    (books.folder / "weekly-inbox-digest.md").write_text(DIGEST)
    assert books.refresh(registry)
    entries = {e.name: e for e in books.entries()}
    assert entries["fix-code"].source == "yours"
    assert entries["fix-code"].replaces_builtin
    assert entries["compare-prices"].source == "built-in"
    spec = next(s for s in registry.specs() if s.name == "use_skill")
    assert "weekly-inbox-digest" in spec.parameters["properties"]["name"]["enum"]
    loaded = await registry.execute(use("u1", "fix-code"))
    assert "0. Run the linter first." in json.loads(loaded.result.content)["steps"]


def test_a_broken_file_is_shown_with_why_and_the_builtin_stays(tmp_path: Path) -> None:
    books, _ = setup(tmp_path)
    books.folder.mkdir(parents=True)
    (books.folder / "fix-code.md").write_text("title: x\nwhen: y\n---\n## Steps\n1. no checks")
    (entry,) = [e for e in books.entries() if e.name == "fix-code"]
    assert entry.skill is None
    assert entry.error is not None
    assert "check the work" in entry.error
    assert next(s for s in books.skills() if s.name == "fix-code") == next(
        s for s in builtin_skills() if s.name == "fix-code"
    )


def test_a_file_in_another_encoding_still_shows(tmp_path: Path) -> None:
    """Saved as UTF-16 by an editor: listed as broken, and its text still opens (to delete it)."""
    books, _ = setup(tmp_path)
    books.folder.mkdir(parents=True)
    (books.folder / "mine.md").write_text("title: Mine\n", encoding="utf-16")
    (entry,) = [e for e in books.entries() if e.name == "mine"]
    assert entry.error is not None
    text, shown, _seen = books.text("mine")
    assert shown.source == "yours"
    assert "\ufffd" in text


async def test_saving_asks_with_the_exact_file_never_for_the_session(tmp_path: Path) -> None:
    books, registry = setup(tmp_path)
    brain = ScriptedBrain(
        [Message.assistant(tool_calls=(save("s1", "weekly-inbox-digest", DIGEST),))]
    )
    events, paused = await run(brain, registry, granted={"anything"})
    assert paused.stop == "approval_pending"
    assert not books.folder.exists()  # nothing saved before the yes
    (request,) = paused.pending
    assert request.summary == "Save a new playbook “Weekly inbox digest”"
    assert request.session is None
    assert request.always == "it changes your playbooks"
    assert request.detail is not None
    assert "+## Check before saying it is done" in request.detail  # the exact file, as a diff
    assert not [e for e in events if isinstance(e, SessionApproved)]
    assert [e for e in events if isinstance(e, ApprovalNeeded)]

    brain2 = ScriptedBrain([Message.assistant("Saved.")])
    _, done = await run(brain2, registry, list(paused.messages), decisions={request.id: True})
    assert done.stop == "final_answer"
    path = books.folder / "weekly-inbox-digest.md"
    assert path.read_text() == DIGEST
    assert stat.S_IMODE(books.folder.stat().st_mode) == 0o700
    spec = next(s for s in registry.specs() if s.name == "use_skill")
    assert "weekly-inbox-digest" in spec.parameters["properties"]["name"]["enum"]


async def test_a_change_shows_the_diff_and_is_pinned_to_the_file_it_showed(
    tmp_path: Path,
) -> None:
    books, registry = setup(tmp_path)
    books.save("weekly-inbox-digest", DIGEST, seen=None)
    changed = DIGEST.replace("2. Group by sender.", "2. Group by sender.\n3. Skip newsletters.")
    brain = ScriptedBrain(
        [Message.assistant(tool_calls=(save("s2", "weekly-inbox-digest", changed),))]
    )
    _, paused = await run(brain, registry)
    (request,) = paused.pending
    assert request.summary == "Change your playbook “Weekly inbox digest”"
    assert request.detail is not None
    assert "+3. Skip newsletters." in request.detail
    # The user edits the file by hand while the card waits: the yes no longer applies.
    (books.folder / "weekly-inbox-digest.md").write_text(DIGEST + "\n<!-- mine -->\n")
    brain2 = ScriptedBrain([Message.assistant("ok")])
    _, again = await run(brain2, registry, list(paused.messages), decisions={request.id: True})
    assert again.stop == "approval_pending"  # asks again, with the file as it is now
    assert "mine" in (books.folder / "weekly-inbox-digest.md").read_text()


async def test_a_card_for_a_built_in_never_replaces_a_file_it_did_not_show(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On a Mac's disk `Fix-Code.md` also answers to fix-code.md but is not listed (PR #104
    review): the card shows the built-in, so a yes must not replace that file."""
    books, registry = setup(tmp_path)
    hidden = books.folder / "fix-code.md"
    hidden.parent.mkdir(parents=True, exist_ok=True)
    hidden.write_text("my own words\n")
    monkeypatch.setattr(Playbooks, "_files", lambda _self: [])
    mine = builtin_text("fix-code").replace("title: Working on code", "title: Mine")
    brain = ScriptedBrain([Message.assistant(tool_calls=(save("s1", "fix-code", mine),))])
    _, paused = await run(brain, registry)
    (request,) = paused.pending
    assert request.summary == "Save your own version of the playbook “Mine”"
    brain2 = ScriptedBrain([Message.assistant("ok")])
    await run(brain2, registry, list(paused.messages), decisions={request.id: True})
    assert hidden.read_text() == "my own words\n"


async def test_a_playbook_that_would_not_load_is_never_offered(tmp_path: Path) -> None:
    _, registry = setup(tmp_path)
    bad = DIGEST.replace(CHECK_HEADING, "## Checks")
    brain = ScriptedBrain(
        [
            Message.assistant(tool_calls=(save("s3", "weekly-inbox-digest", bad),)),
            Message.assistant("no"),
        ]
    )
    _, out = await run(brain, registry)
    assert out.stop == "final_answer"  # nothing to approve: the brain heard why
    assert "how to check the work" in out.tool_outcomes[0].result.content


def test_a_delete_that_cannot_finish_leaves_the_playbook_where_it_was(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PR #104 review: the file is moved aside before it is checked. If it can't be read then,
    or the disk has no hard links to put it back with, it still goes back under its name."""
    books, _ = setup(tmp_path)
    path = books.editable("fix-code")
    seen = digest(path)

    def unreadable(p: Path) -> str | None:
        raise PermissionError(13, "Permission denied", str(p))

    monkeypatch.setattr("enzo.skills.user.digest", unreadable)
    with pytest.raises(PlaybookError, match="nothing was deleted"):
        books.delete("fix-code", seen=seen)
    monkeypatch.undo()
    assert path.read_text() == builtin_text("fix-code")

    def no_hard_links(*_args: object) -> None:
        raise OSError(1, "Operation not permitted")

    monkeypatch.setattr("enzo.skills.user.os.link", no_hard_links)
    with pytest.raises(PlaybookError, match="changed after you saw it"):
        books.delete("fix-code", seen="something else")
    assert path.read_text() == builtin_text("fix-code")
    assert [p.name for p in books.folder.iterdir()] == ["fix-code.md"]  # nothing left aside


def test_deleting_removes_only_the_users_file(tmp_path: Path) -> None:
    books, _ = setup(tmp_path)
    with pytest.raises(PlaybookError, match="built-in"):
        books.delete("fix-code")
    path = books.editable("fix-code")  # a copy of the built-in to edit
    assert path.read_text() == builtin_text("fix-code")
    assert books.delete("fix-code").path == path
    assert not path.exists()
    assert next(e for e in books.entries() if e.name == "fix-code").source == "built-in"


# ---- out of reach of Enzo's own tools (ADR 0050) ------------------------------------------


def command(cid: str, text: str) -> ToolCall:
    return ToolCall(id=cid, name="run_command", arguments_json=json.dumps({"command": text}))


@pytest.mark.parametrize(
    "text",
    [
        "cat ~/.config/enzo/skills/fix-code.md",
        "cat $HOME/.config/enzo/skills/fix-code.md",
        "echo x > ${HOME}/.config//enzo/skills/x.md",
        'cd ~ && cat ".CONFIG/Enzo/skills/x.md"',
        'ls "$XDG_CONFIG_HOME"',
        "cat {config}/skills/fix-code.md",
    ],
)
async def test_commands_never_reach_the_playbooks_folder(tmp_path: Path, text: str) -> None:
    config = tmp_path / "config"
    workspace = tmp_path / "Enzo"
    workspace.mkdir()
    registry = ToolRegistry(shell_tools(workspace, private=(config,)))
    brain = ScriptedBrain(
        [
            Message.assistant(tool_calls=(command("r1", text.replace("{config}", str(config))),)),
            Message.assistant("ok"),
        ]
    )
    events, out = await run(brain, registry)
    assert out.stop == "final_answer"  # refused before anyone was asked
    assert not [e for e in events if isinstance(e, ApprovalNeeded)]
    assert "settings folder" in out.tool_outcomes[0].result.content


async def test_other_commands_still_ask_as_usual(tmp_path: Path) -> None:
    workspace = tmp_path / "Enzo"
    workspace.mkdir()
    registry = ToolRegistry(shell_tools(workspace, private=(tmp_path / "config",)))
    brain = ScriptedBrain([Message.assistant(tool_calls=(command("r2", "ls ~/.config"),))])
    _, out = await run(brain, registry)
    assert out.stop == "approval_pending"


async def test_documents_and_files_never_reach_the_playbooks_folder(tmp_path: Path) -> None:
    config = tmp_path / "config"
    books = Playbooks(config / "skills")
    books.save("weekly-inbox-digest", DIGEST, seen=None)
    workspace = tmp_path / "Enzo"
    workspace.mkdir()
    # A link inside the Enzo folder that leads to the playbooks folder.
    (workspace / "books").symlink_to(books.folder)
    registry = ToolRegistry(
        [*file_tools(workspace), *document_tools(workspace, None, private=(config,))]
    )
    target = str(books.folder / "weekly-inbox-digest.md")
    calls = (
        ToolCall(id="d1", name="read_document", arguments_json=json.dumps({"path": target})),
        ToolCall(
            id="d2",
            name="read_file",
            arguments_json=json.dumps({"path": "books/weekly-inbox-digest.md"}),
        ),
        ToolCall(
            id="d3",
            name="edit_file",
            arguments_json=json.dumps(
                {"path": "books/weekly-inbox-digest.md", "old_text": "Steps", "new_text": "x"}
            ),
        ),
    )
    brain = ScriptedBrain([Message.assistant(tool_calls=calls), Message.assistant("ok")])
    events, out = await run(brain, registry)
    assert not [e for e in events if isinstance(e, ApprovalNeeded)]
    results = {o.call.id: o.result.content for o in out.tool_outcomes}
    assert "settings folder" in results["d1"]
    assert "outside the workspace" in results["d2"]
    assert out.tool_outcomes[2].status != "ok"
    assert books.folder.joinpath("weekly-inbox-digest.md").read_text() == DIGEST


def test_saving_refuses_a_file_that_changed_or_would_not_load(tmp_path: Path) -> None:
    books, _ = setup(tmp_path)
    books.save("weekly-inbox-digest", DIGEST, seen=None)
    with pytest.raises(PlaybookError, match="changed after you saw it"):
        books.save("weekly-inbox-digest", DIGEST, seen=None)  # it is not new any more
    with pytest.raises(SkillError, match="how to check the work"):
        books.save("other", DIGEST.replace(CHECK_HEADING, "## Checks"), seen=None)
    assert not (books.folder / "other.md").exists()


def test_working_on_code_says_how_a_push_is_made() -> None:
    """ "Enzo never pushes" made real AI answer that it can't, though run_command can."""
    text = builtin_text("fix-code") or ""
    assert "never pushes" not in text
    assert "use run_command with git or gh" in text
