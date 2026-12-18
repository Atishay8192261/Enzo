"""Enzo suggests playbooks from repeated asks, and changes after a correction (ADR 0050).

Tests share one database: each ask uses words no other test uses.
"""

import json
import uuid
from pathlib import Path

from enzo.agent.approvals import approval_request
from enzo.brain import Message, ToolCall, ToolResult
from enzo.skills import skill_tools
from enzo.skills.learn import Coach, last_playbook, similar, words
from enzo.skills.user import Playbooks, SaveParams
from enzo.store.repository import Store
from enzo.tools import ToolRegistry


async def asked(store: Store, *texts: str) -> uuid.UUID:
    chat = await store.create_conversation(title="asks")
    for text in texts:
        await store.save_turn(
            chat, messages=[Message.user(text), Message.assistant("done")], origin="user"
        )
    return chat


def coach(store: Store, tmp_path: Path) -> Coach:
    return Coach(store, Playbooks(tmp_path / "skills"), ToolRegistry(skill_tools()))


def test_similar_asks_share_most_of_their_words() -> None:
    a = words("Summarize my zorbleflux invoices from this week please")
    assert similar(a, words("summarise the zorbleflux invoices for this week"))
    assert similar(a, words("can you summarize zorbleflux invoices?"))
    assert not similar(a, words("pay the zorbleflux invoice"))
    assert not similar(a, words("what's the weather"))


def test_how_to_answer_is_not_what_was_asked() -> None:
    """Found live: three "In one short line: say hi" asks made a long web search a routine."""
    search = words("Search the web: what is the latest stable version of Python? One short line.")
    assert not similar(search, words("In one short line: say hi."))
    assert not similar(search, words("briefly, in two sentences: say bye"))
    # The same ask in another shape is still the same ask.
    a = words("Summarize my zorbleflux invoices in one short line")
    assert similar(a, words("summarize the zorbleflux invoices, in bullet points"))


async def test_the_third_similar_ask_brings_a_playbook_suggestion(
    store: Store, tmp_path: Path
) -> None:
    c = coach(store, tmp_path)
    await asked(store, "summarize my quuxnet expenses for this week")
    second = "summarize the quuxnet expenses of this week"
    assert await c.note(second, [], "user") is None  # twice is not a routine yet
    await asked(store, second)
    note = await c.note("please summarize my quuxnet expenses this week", [], "user")
    assert note is not None
    assert "3 times" in note
    assert "summarize my quuxnet expenses for this week" in note  # the user's own words
    assert "save_playbook" in note
    assert "approves the exact file on a card" in note
    # Only for the user's own message: never for a scheduled run or a helper's brief.
    assert await c.note("summarize my quuxnet expenses this week", [], "schedule") is None


async def test_no_suggestion_once_offered_or_when_a_playbook_covers_it(
    store: Store, tmp_path: Path
) -> None:
    c = coach(store, tmp_path)
    chat = await asked(store, "draft the blorptastic newsletter", "draft blorptastic newsletter")
    assert await c.note("draft the blorptastic newsletter now", [], "user") is not None
    # A playbook card was shown after these asks began: Enzo does not offer again.
    args = SaveParams(name="blorp-newsletter", content="x")
    call = ToolCall(id="sp1", name="save_playbook", arguments_json=args.model_dump_json())
    await store.save_turn(chat, messages=[], pending=[approval_request(call, args)])
    assert await c.note("draft the blorptastic newsletter now", [], "user") is None

    other = coach(store, tmp_path / "b")
    await asked(store, "plan a wibblewobble trip", "plan the wibblewobble trip")
    other.playbooks.save(
        "wibblewobble-trips",
        "title: Planning wibblewobble trips\nwhen: the user wants to plan a wibblewobble trip\n"
        "---\n## Steps\n1. x\n## Check before saying it is done\n- y\n## Present\n- z\n",
        seen=None,
    )
    assert await other.note("plan my wibblewobble trip", [], "user") is None


def test_a_correction_after_a_playbook_brings_an_edit_suggestion() -> None:
    used = ToolCall(id="u1", name="use_skill", arguments_json=json.dumps({"name": "fix-code"}))
    history = [
        Message.user("fix the bug"),
        Message.assistant(tool_calls=(used,)),
        Message.assistant("Fixed it."),
    ]
    assert last_playbook(history) == "fix-code"
    assert last_playbook([*history, Message.user("thanks"), Message.assistant("ok")]) is None


def test_a_rejected_playbook_call_is_not_a_playbook_followed() -> None:
    """A model's malformed call must not break the next message (Devin on PR #96)."""
    for args in ("null", "[]", '"fix-code"', "3"):
        bad = ToolCall(id="u3", name="use_skill", arguments_json=args)
        history = [Message.user("fix it"), Message.assistant(tool_calls=(bad,))]
        assert last_playbook(history) is None
    used = ToolCall(id="u4", name="use_skill", arguments_json=json.dumps({"name": "fix-code"}))
    refused = ToolResult(call_id="u4", name="use_skill", content="no such", is_error=True)
    history = [Message.user("fix it"), Message.assistant(tool_calls=(used,)), Message.tool(refused)]
    assert last_playbook(history) is None


async def test_the_correction_note_names_the_playbook(store: Store, tmp_path: Path) -> None:
    used = ToolCall(id="u2", name="use_skill", arguments_json=json.dumps({"name": "fix-code"}))
    history = [
        Message.user("fix it"),
        Message.assistant(tool_calls=(used,)),
        Message.assistant("ok"),
    ]
    note = await coach(store, tmp_path).note("no, always run the linter too", history, "user")
    assert note is not None
    assert "“fix-code”" in note
    assert "save_playbook" in note


async def test_only_what_the_user_typed_counts(store: Store, tmp_path: Path) -> None:
    """A scheduled run's instruction repeats by design: it is not the user asking again."""
    chat = await store.create_conversation(title="runs")
    for _ in range(3):
        await store.save_turn(
            chat,
            messages=[Message.user("check the snorkelplex prices"), Message.assistant("ok")],
            marked=(0, "schedule"),
        )
    assert await coach(store, tmp_path).note("check the snorkelplex prices", [], "user") is None


async def test_asks_in_a_temporary_chat_never_count(store: Store, tmp_path: Path) -> None:
    """A temporary chat is not remembered (ADR 0065): its asks never make a routine, and are
    never quoted into another chat's prompt."""
    chat = await store.create_conversation(title="temp", temporary=True)
    for text in ("summarize my glorvax oncology notes", "summarize the glorvax oncology notes"):
        await store.save_turn(
            chat, messages=[Message.user(text), Message.assistant("done")], origin="user"
        )
    note = await coach(store, tmp_path).note("summarize my glorvax oncology notes", [], "user")
    assert note is None
    await store.keep(chat)  # kept: an ordinary chat, whose asks count
    note = await coach(store, tmp_path).note("summarize my glorvax oncology notes", [], "user")
    assert note is not None
    assert "glorvax oncology" in note
