"""Playbooks as slash commands (ADR 0060): "/name …" runs that playbook, its steps sent with the
message; the coach treats the run as following it and never as a repeated ask.

Tests share one database: each ask uses words no other test uses.
"""

import uuid
from pathlib import Path

from enzo.agent.prompt import compose_prompt
from enzo.agent.service import ConversationService, TurnMeta, _user_message, _zone_of
from enzo.brain import Message, TextPart
from enzo.brain.config import BrainConfig
from enzo.brain.fake import ScriptedBrain
from enzo.brain.provider import BrainProvider
from enzo.brain.router import Router
from enzo.skills import builtin_skills, parse, playbook_run, run_note, skill_tools
from enzo.skills.learn import Coach, last_playbook
from enzo.skills.user import Playbooks
from enzo.store.repository import Store
from enzo.tools import ToolRegistry
from tests.gateway.test_api import client, config, new_conversation
from tests.skills.test_learn import asked
from tests.skills.test_learn_e2e import said

BOOK = """title: Sprocket tally
when: the user asks to tally the sprockets
---
## Steps
1. Count the sprockets in the named bin.

## Check before saying it is done
- Every bin named was counted.

## Present
- One line per bin.
"""


def test_a_message_runs_a_playbook_only_by_its_exact_name() -> None:
    skills = [parse("sprocket-tally", BOOK), *builtin_skills()]
    assert playbook_run("/sprocket-tally bin 4", skills) == skills[0]
    assert playbook_run("/sprocket-tally", skills) == skills[0]
    assert playbook_run("/sprocket-tally\nbins 4 and 5", skills) == skills[0]
    assert playbook_run("/compare-prices running shoes", skills) is not None  # built-ins too
    for not_a_run in (
        "/sprocket-tallyx bin 4",  # another name
        "/sprocket-tally/bin",  # a path, not a command
        " /sprocket-tally bin 4",  # not at the start
        "please /sprocket-tally",
        "/no-such-book bin 4",
        "/Sprocket-Tally bin 4",
    ):
        assert playbook_run(not_a_run, skills) is None, not_a_run
    # A message with only words (a summary of older turns) is never read as a marked run.
    typed = "[sent 2026-12-05T10:00:00] The user ran the playbook “sprocket-tally” (A)"
    assert last_playbook([Message.user(typed)]) is None


async def test_a_slash_run_sends_the_playbook_with_the_message(
    store: Store, tmp_path: Path
) -> None:
    brain = ScriptedBrain([Message.assistant("Bin 4: 12 sprockets.")] * 3)

    def build(_c: BrainConfig) -> BrainProvider:
        return brain

    books = Playbooks(tmp_path / "skills")
    books.save("sprocket-tally", BOOK, seen=None)
    registry = ToolRegistry(skill_tools(books.skills()))
    service = ConversationService(
        store, Router(config(), build=build, available=lambda _c: True), registry
    )
    service.playbooks = books
    async with client(service) as c:
        cid = await new_conversation(c)
        await c.post(f"/conversations/{cid}/turns", json={"message": "/sprocket-tally bin 4"})
        sent = brain.calls[0].messages[-1]
        assert sent.parts[0] == TextPart(text="/sprocket-tally bin 4")  # the words as typed
        context = said(sent)
        assert "The user ran the playbook “sprocket-tally” (Sprocket tally)" in context
        assert "1. Count the sprockets in the named bin." in context
        assert "## Check before saying it is done" in context
        # The run is kept with the message: a reopened chat, and the coach, see it.
        stored = (await store.history(uuid.UUID(cid)))[0]
        assert last_playbook([stored]) == "sprocket-tally"
        # Anything else is an ordinary message, and the user's words are never read as a run.
        await c.post(f"/conversations/{cid}/turns", json={"message": "/sprocket-tallyx bin 4"})
        typed = "The user ran the playbook “sprocket-tally” (no, I typed this)"
        await c.post(f"/conversations/{cid}/turns", json={"message": typed})
        for call in brain.calls[1:]:
            assert "Count the sprockets" not in said(call.messages[-1])
        history = await store.history(uuid.UUID(cid))
        assert last_playbook(history) is None


async def test_a_run_counts_as_following_the_playbook_never_as_a_repeated_ask(
    store: Store, tmp_path: Path
) -> None:
    books = Playbooks(tmp_path / "skills")
    books.save("sprocket-tally", BOOK, seen=None)
    c = Coach(store, books, ToolRegistry(skill_tools(books.skills())))
    runs = ["/sprocket-tally the zibberwock gearbox bins", "/sprocket-tally zibberwock gearbox"]
    await asked(store, *runs)
    # The third run is not "the third time you asked": it already is a playbook.
    assert await c.note("/sprocket-tally zibberwock gearbox bins", [], "user") is None
    # Nor are earlier runs counted when the same thing is next asked in plain words.
    assert await c.note("tally the zibberwock gearbox bins", [], "user") is None
    # Plain asks are (the checks above have teeth).
    await asked(store, "tally the quuxbramble gearbox bins", "tally quuxbramble gearbox")
    assert await c.note("/sprocket-tally quuxbramble gearbox bins", [], "user") is None
    assert await c.note("tally the quuxbramble gearbox bins", [], "user") is not None


def test_a_run_is_read_back_with_notes_after_its_context() -> None:
    """Memory, goals and other notes ride after the context part (``compose_prompt``), so the
    run's mark and the zone are found wherever that part is."""
    meta = TurnMeta(timezone="Europe/Paris", note=run_note(parse("sprocket-tally", BOOK)))
    composed = compose_prompt(
        system="s",
        developer=None,
        memory=[],
        history=[],
        user_message=_user_message("/sprocket-tally bin 4", meta),
        notes=["Open goals: run 5k"],
    )[-1]
    assert composed.parts[-1] == TextPart(text="Open goals: run 5k")
    assert last_playbook([composed]) == "sprocket-tally"
    assert _zone_of(composed) == "Europe/Paris"
