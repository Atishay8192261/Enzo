"""Ideas (ADR 0059): the user's own some-day ideas and Enzo's suggestions, kept until started or
dismissed; a suggested playbook is kept there and never suggested twice."""

import json
import uuid
from pathlib import Path
from typing import Any

import pytest

from enzo.brain import ToolCall
from enzo.context import conversation_var
from enzo.ideas import IdeaRefusedError, Ideas
from enzo.ideas.tools import idea_tools
from enzo.skills import skill_tools
from enzo.skills.learn import Coach
from enzo.skills.user import Playbooks
from enzo.store.repository import Store
from enzo.tools import ToolRegistry
from tests.skills.test_learn import asked


@pytest.fixture
def ideas(store: Store) -> Ideas:
    return Ideas(store.engine)


async def test_an_idea_is_kept_once_and_linked_to_its_chat(store: Store, ideas: Ideas) -> None:
    chat = await store.create_conversation(title="ideas")
    token = conversation_var.set(str(chat))
    try:
        kept = await ideas.add("  Learn to make\nsourdough bread ", "user")
        again = await ideas.add("learn to make SOURDOUGH bread", "user")
    finally:
        conversation_var.reset(token)
    assert kept.text == "Learn to make sourdough bread"  # one plain line
    assert again.id == kept.id  # the same open idea is not kept twice
    assert kept.source == "user"
    assert kept.why is None
    assert kept.conversation_id == chat
    assert [i.id for i in await ideas.open()] == [kept.id]


async def test_wildcards_in_an_idea_match_only_themselves(ideas: Ideas) -> None:
    first = await ideas.add("Read 1000 of the manual", "user")
    assert (await ideas.add("Read 100% of the manual", "user")).id != first.id
    other = await ideas.add("Try axb testing", "user")
    assert (await ideas.add("Try a_b testing", "user")).id != other.id


async def test_an_idea_from_a_chat_that_is_gone_is_kept_without_it(ideas: Ideas) -> None:
    token = conversation_var.set(str(uuid.uuid4()))
    try:
        kept = await ideas.add("Plant tulips", "user")
    finally:
        conversation_var.reset(token)
    assert kept.conversation_id is None


async def test_secrets_and_empty_ideas_are_refused(ideas: Ideas) -> None:
    with pytest.raises(IdeaRefusedError, match="never kept"):
        await ideas.add("remember my api key: abc123xyz", "user")
    with pytest.raises(IdeaRefusedError, match="never kept"):
        await ideas.add("Plan the trip", "enzo", why="my password is hunter2")
    with pytest.raises(IdeaRefusedError, match="some words"):
        await ideas.add(" \n ", "user")
    assert await ideas.open() == []


async def test_started_and_dismissed_ideas_leave_the_open_list(ideas: Ideas) -> None:
    a = await ideas.add("Visit the glass museum", "user")
    b = await ideas.add("Try a standing desk", "enzo", why="You mentioned back pain twice.")
    started = await ideas.close(a.id, "started")
    assert started.status == "started"
    assert started.closed_at is not None
    assert (await ideas.close(a.id, "dismissed")).status == "started"  # the first outcome stays
    await ideas.close(b.id, "dismissed")
    assert await ideas.open() == []
    assert {(i.id, i.status) for i in await ideas.closed()} == {
        (a.id, "started"),
        (b.id, "dismissed"),
    }
    # A closed idea can be kept again, as a new one.
    assert (await ideas.add("Visit the glass museum", "user")).id not in {a.id, b.id}
    with pytest.raises(IdeaRefusedError, match="no idea #999"):
        await ideas.close(999, "started")


async def test_the_brain_keeps_its_own_suggestion_only_with_a_reason(ideas: Ideas) -> None:
    registry = ToolRegistry(idea_tools(ideas))

    async def run(name: str, **args: object) -> Any:
        out = await registry.execute(ToolCall(id=name, name=name, arguments_json=json.dumps(args)))
        return json.loads(out.result.content)

    refused = await run("keep_idea", text="Try the new ramen place", mine=False)
    assert "say why" in json.dumps(refused)
    assert await ideas.open() == []
    mine = await run("keep_idea", text="Build a birdhouse", mine=True)
    assert mine["by"] == "user"
    theirs = await run(
        "keep_idea", text="Renew the passport early", mine=False, why="It expires in 4 months."
    )
    assert theirs["by"] == "enzo"
    listed = await run("list_ideas")
    assert [i["text"] for i in listed["ideas"]] == [
        "Renew the passport early",
        "Build a birdhouse",
    ]
    closed = await run("close_idea", idea=mine["number"], outcome="dismissed")
    assert closed["status"] == "dismissed"
    assert len((await run("list_ideas", include_closed=True))["ideas"]) == 2


async def test_a_suggested_playbook_waits_in_ideas_and_is_never_suggested_twice(
    store: Store, ideas: Ideas, tmp_path: Path
) -> None:
    c = Coach(store, Playbooks(tmp_path / "skills"), ToolRegistry(skill_tools()), ideas)
    await asked(store, "tally my vorpelgrind receipts", "tally the vorpelgrind receipts")
    note = await c.note("please tally my vorpelgrind receipts", [], "user")
    assert note is not None
    assert "waits in their Ideas" in note
    [kept] = await ideas.open()
    assert kept.source == "enzo"
    assert kept.text == "Make a playbook for “please tally my vorpelgrind receipts”"
    assert kept.why is not None
    assert kept.why.startswith("You asked for this 3 times (before: ")
    # Both earlier asks were today: the day is named once, not once per ask.
    days = kept.why.removeprefix("You asked for this 3 times (before: ").removesuffix(").")
    assert days.split(", ") == list(dict.fromkeys(days.split(", ")))
    assert days.count(" ") == 1, days
    # Asked again without saving it: the suggestion is already waiting, so no new note.
    await asked(store, "please tally my vorpelgrind receipts")
    assert await c.note("tally vorpelgrind receipts again", [], "user") is None
    # Dismissed: still never suggested again.
    await ideas.close(kept.id, "dismissed")
    assert await c.note("tally all my vorpelgrind receipts", [], "user") is None
    assert await ideas.open() == []


async def test_a_repeated_ask_holding_a_secret_never_stops_the_turn_and_is_never_kept(
    store: Store, ideas: Ideas, tmp_path: Path
) -> None:
    """The coach runs before the turn: a suggestion Ideas refuses must not abort the message,
    and the ask it would keep is checked too (a secret past the title's cut is still a secret)."""
    c = Coach(store, Playbooks(tmp_path / "skills"), ToolRegistry(skill_tools()), ideas)
    early = "my api key: abc123xyz so tally the quillbarrow receipts"
    await asked(store, early, early)
    assert await c.note(early, [], "user") is None  # no offer, and no exception
    late = "tally the quillbarrow receipts for the quarterly report again, my api key: abc123xyz"
    await asked(store, late, late)
    assert await c.note(late, [], "user") is None
    assert await ideas.open() == []
    assert await ideas.asks() == []
    with pytest.raises(IdeaRefusedError):
        await ideas.add("Make a playbook", "enzo", why="asked often", ask=late)
