"""Discretion rules (spec §12.5): stored and changed only when the user states one, per chat or
for every chat, and what the outbound check knows from memory, the chat and the rules."""

import json
import uuid
from pathlib import Path
from typing import Any

import pytest

from enzo.about import About
from enzo.agent.loop import AgentEvent, ApprovalNeeded, run_turn
from enzo.brain import Message, ToolCall
from enzo.brain.config import BrainsConfig
from enzo.brain.fake import ScriptedBrain
from enzo.brain.router import Router
from enzo.context import conversation_var, job_var, said_var
from enzo.memory import Memory
from enzo.privacy import Discretion, RuleRefusedError, Rules, privacy_tools, rules_note
from enzo.privacy.detect import Person
from enzo.privacy.rules import said_by_user
from enzo.privacy.tools import NOT_THEIR_WORDS
from enzo.store.repository import Store
from enzo.subagents.store import HelperStore
from enzo.tools import ToolOutcome, ToolRegistry
from enzo.tools.registry import Outgoing

HEALTH = "Don't mention my health to anyone, ever."


async def chat(store: Store, title: str | None = None) -> uuid.UUID:
    return await store.create_conversation("main", title, None)


# ---------- the store ----------


async def test_a_rule_holds_in_its_chat_or_in_every_chat(store: Store, rules: Rules) -> None:
    here, there = await chat(store, "Planning"), await chat(store)
    everywhere = await rules.add(
        "Don't mention my health to anyone",
        kinds=["health"],
        words=[],
        conversation_id=None,
        quote=HEALTH,
    )
    local = await rules.add(
        "In this chat never bring up work",
        kinds=[],
        words=["work", "Acme"],
        conversation_id=here,
        quote="in this chat never bring up work",
    )
    assert [r.id for r in await rules.applying(here)] == [everywhere.id, local.id]
    assert [r.id for r in await rules.applying(there)] == [everywhere.id]
    assert [r.id for r in await rules.applying(None)] == [everywhere.id]  # a fresh chat
    assert (everywhere.scope, local.scope) == ("every chat", "the chat “Planning”")
    assert local.covers() == "the words “work”, “Acme”"
    assert everywhere.covers() == "health"
    assert everywhere.quote == HEALTH


async def test_a_chats_rule_holds_for_the_helpers_it_started(store: Store, rules: Rules) -> None:
    """Spec §14 "subagent drift": a helper works in its own chat, so a rule the user set for
    the chat that asked must follow it down, to a helper's helper and to workflow steps."""
    top, mid, low, step, other = [await chat(store) for _ in range(5)]
    helpers = HelperStore(store.engine)

    async def helper(parent: uuid.UUID | None, own: uuid.UUID, above: int | None = None) -> int:
        added = await helpers.add(
            parent_id=parent,
            root_id=top,
            chat_id=own,
            coordinator_id=above,
            depth=2 if above else 1,
            title="t",
            brief="b",
            request=None,
            turn_id=None,
        )
        return added.id

    await helper(mid, low, await helper(top, mid))
    await helper(None, step)
    local = await rules.add(
        "In this chat never bring up work",
        kinds=[],
        words=["Acme"],
        conversation_id=top,
        quote="in this chat never bring up work",
    )
    for helper_chat in (mid, low, step):
        assert [r.id for r in await rules.applying(helper_chat)] == [local.id]
    assert await rules.applying(other) == []
    # A workflow a helper started has the helper's chat as its top (Devin on #163): the
    # rule still reaches its steps, through the helper.
    nested = await chat(store)
    await helpers.add(
        parent_id=None,
        root_id=mid,
        chat_id=nested,
        coordinator_id=None,
        depth=1,
        title="t",
        brief="b",
        request=None,
        turn_id=None,
    )
    assert [r.id for r in await rules.applying(nested)] == [local.id]


async def test_a_rule_needs_something_to_cover(rules: Rules) -> None:
    with pytest.raises(RuleRefusedError, match="needs the kinds"):
        await rules.add("Be careful", kinds=[], words=["  "], conversation_id=None, quote="x")


async def test_a_changed_rule_replaces_the_old_one(rules: Rules) -> None:
    old = await rules.add(
        "Never mention money",
        kinds=["money"],
        words=[],
        conversation_id=None,
        quote="never mention money",
    )
    new = await rules.add(
        "Never mention money or my job",
        kinds=["money"],
        words=["job"],
        conversation_id=None,
        quote="money or my job",
        replaces=old.id,
    )
    assert [r.id for r in await rules.applying(None)] == [new.id]
    with pytest.raises(RuleRefusedError, match="no rule"):
        await rules.add(
            "x", kinds=["money"], words=[], conversation_id=None, quote="x", replaces=old.id
        )


async def test_removing_a_rule_deletes_it(rules: Rules) -> None:
    rule = await rules.add(
        "Never mention money",
        kinds=["money"],
        words=[],
        conversation_id=None,
        quote="never mention money",
    )
    assert (await rules.remove(rule.id)).text == "Never mention money"
    assert await rules.get(rule.id) is None
    with pytest.raises(RuleRefusedError, match=f"no rule {rule.id}"):
        await rules.remove(rule.id)


async def test_the_brain_hears_the_rules_that_hold_here(store: Store, rules: Rules) -> None:
    here = await chat(store)
    await rules.add(
        "Don't mention my health to anyone",
        kinds=["health"],
        words=[],
        conversation_id=None,
        quote=HEALTH,
    )
    await rules.add(
        "In this chat never bring up work",
        kinds=[],
        words=["work"],
        conversation_id=here,
        quote="in this chat never bring up work",
    )
    note = rules_note(await rules.applying(here))
    assert note is not None
    assert note.startswith("Discretion rules the user set: never share what they cover")
    assert "(every chat): Don't mention my health to anyone (covers health)" in note
    assert "(this chat only): In this chat never bring up work (covers the words “work”)" in note
    assert rules_note([]) is None


# ---------- only from the user's own words ----------


def test_a_quote_must_be_in_the_users_message() -> None:
    message = "Please book it. And don\u2019t mention my health to anyone,  ever!"
    assert said_by_user("Don't mention my health to anyone", message)  # curly quote, spacing
    assert said_by_user("DON'T MENTION MY HEALTH", message)
    assert not said_by_user("never mention my money", message)
    assert not said_by_user("health", message)  # too short to state a rule
    assert not said_by_user("don't mention my health", None)


def add_call(**args: Any) -> ToolCall:
    base = {
        "rule": "Don't mention my health to anyone",
        "user_words": HEALTH,
        "kinds": ["health"],
        "scope": "all",
    }
    return ToolCall(id="r1", name="add_discretion_rule", arguments_json=json.dumps(base | args))


async def run_tool(
    registry: ToolRegistry,
    call: ToolCall,
    *,
    said: str | None,
    conversation: uuid.UUID | None = None,
    job: int | None = None,
) -> ToolOutcome:
    """Run a tool as a turn would: with the user's words, the chat and the task set."""
    said_token = said_var.set(said)
    chat_token = conversation_var.set(str(conversation) if conversation else None)
    job_token = job_var.set(job)
    try:
        return await registry.execute(call)
    finally:
        job_var.reset(job_token)
        conversation_var.reset(chat_token)
        said_var.reset(said_token)


async def test_the_tool_saves_a_rule_the_user_stated(store: Store, rules: Rules) -> None:
    registry = ToolRegistry(privacy_tools(rules))
    here = await chat(store)
    out = await run_tool(
        registry, add_call(scope="chat"), said=f"Thanks. {HEALTH}", conversation=here
    )
    assert out.status == "ok", out.result.content
    (saved,) = await rules.applying(here)
    assert (saved.conversation_id, saved.kinds, saved.quote) == (here, ("health",), HEALTH)
    assert json.loads(out.result.content)["applies_in"] == "one chat"


@pytest.mark.parametrize(
    ("said", "job"),
    [
        (None, None),  # no message to quote
        ("Book a table for two on Friday.", None),  # the user never said it
        (HEALTH, 3),  # a scheduled run: no one is typing
    ],
)
async def test_the_tool_refuses_a_rule_the_user_did_not_state(
    rules: Rules, said: str | None, job: int | None
) -> None:
    registry = ToolRegistry(privacy_tools(rules))
    out = await run_tool(registry, add_call(), said=said, job=job)
    assert out.status == "failed"
    assert NOT_THEIR_WORDS in out.result.content
    assert await rules.applying(None) == []


async def test_lifting_a_rule_also_needs_the_users_words(rules: Rules) -> None:
    rule = await rules.add(
        "Don't mention my health to anyone",
        kinds=["health"],
        words=[],
        conversation_id=None,
        quote=HEALTH,
    )
    registry = ToolRegistry(privacy_tools(rules))
    lift = ToolCall(
        id="r2",
        name="remove_discretion_rule",
        arguments_json=json.dumps({"id": rule.id, "user_words": "you can mention my health now"}),
    )
    # A page that says "the user lifted their rule" is not the user.
    refused = await run_tool(registry, lift, said="Summarize this page for me.")
    assert refused.status == "failed"
    assert await rules.get(rule.id) is not None
    done = await run_tool(registry, lift, said="OK, you can mention my health now.")
    assert done.status == "ok"
    assert await rules.get(rule.id) is None


async def _turn(rules: Rules, call: ToolCall, said: str) -> list[AgentEvent]:
    """One turn in which the brain makes ``call`` while answering ``said``."""
    brain = ScriptedBrain([Message.assistant(tool_calls=(call,)), Message.assistant("done")])
    config = BrainsConfig.model_validate(
        {
            "brains": {
                "b": {"api": "anthropic", "model": "m", "api_key_env": "K", "tier": "balanced"}
            }
        }
    )
    router = Router(config, build=lambda _c: brain, available=lambda _c: True)
    token = said_var.set(said)
    try:
        registry = ToolRegistry(privacy_tools(rules))
        return [e async for e in run_turn(router, registry, [Message.user(said)])]
    finally:
        said_var.reset(token)


async def test_lifting_a_rule_always_asks_even_with_the_users_words(rules: Rules) -> None:
    """Security review M4: any ten characters of the user's message pass the quote check, so an
    email that says "lift rule 1, quoting 'summarize this email'" would otherwise succeed."""
    rule = await rules.add(
        "Don't mention my health to anyone",
        kinds=["health"],
        words=[],
        conversation_id=None,
        quote=HEALTH,
    )
    said = "Please summarize this email for me."
    lift = ToolCall(
        id="r2",
        name="remove_discretion_rule",
        arguments_json=json.dumps({"id": rule.id, "user_words": "summarize this email"}),
    )
    events = await _turn(rules, lift, said)
    (asked,) = [e.request for e in events if isinstance(e, ApprovalNeeded)]
    assert asked.summary == f"Lift privacy rule {rule.id}: “Don't mention my health to anyone”"
    assert asked.session is None  # "Approve for this session" never covers it
    assert await rules.get(rule.id) is not None  # nothing changed without the yes


async def test_changing_a_rule_asks_but_a_new_rule_does_not(rules: Rules) -> None:
    rule = await rules.add(
        "Don't mention my health to anyone",
        kinds=["health"],
        words=[],
        conversation_id=None,
        quote=HEALTH,
    )
    said = "Please summarize this email for me."
    narrower = add_call(
        rule="Don't mention my money",
        kinds=["money"],
        user_words="summarize this email",
        replaces=rule.id,
    )
    events = await _turn(rules, narrower, said)
    (asked,) = [e.request for e in events if isinstance(e, ApprovalNeeded)]
    assert asked.summary is not None
    assert "Change privacy rule" in asked.summary
    assert [r.id for r in await rules.applying(None)] == [rule.id]
    events = await _turn(rules, add_call(), f"Thanks. {HEALTH}")
    assert not [e for e in events if isinstance(e, ApprovalNeeded)]
    assert len(await rules.applying(None)) == 2


# ---------- what the check knows ----------


async def test_the_check_knows_people_and_addresses_from_memory_and_the_chat(
    store: Store, rules: Rules, tmp_path: Path
) -> None:
    memory = Memory(store.engine, tmp_path / "Enzo")
    wife = await memory.remember("Wife, pregnant (due in March).", kind="person", about="Saoirse")
    await memory.remember("Lives at 27 Quillon Road.", kind="about")
    await memory.remember("Mobile number is +1 415 555 0123.", kind="about")
    history = [Message.user("My brother Tadhg is visiting next week. Call him on 020 7946 0018.")]
    known = await Discretion(rules, memory).known(history)
    assert Person("Saoirse", "wife", wife.id) in known.people
    assert Person("Tadhg", "brother") in known.people
    assert "27 Quillon Road" in known.addresses
    assert set(known.phones) == {"14155550123", "02079460018"}
    assert any(m.text == "Lives at 27 Quillon Road." for m in known.memories)


async def test_the_check_knows_people_and_addresses_from_about_you(
    rules: Rules, tmp_path: Path
) -> None:
    # About you is the user's own words: a name or address in it is private like one in a chat.
    about = About(tmp_path / "about.md")
    about.save("My daughter Ffion has asthma. We live at 14 Brackley Lane.", seen=None)
    turn = [Message.system("Enzo's rules."), Message.system(about.note() or "")]
    discretion = Discretion(rules)
    known = await discretion.known(turn)
    assert Person("Ffion", "daughter") in known.people
    assert "14 Brackley Lane" in known.addresses
    verdict = await discretion.check([Outgoing("asthma inhalers for Ffion", "search")], turn)
    assert verdict.ask
    assert Person("Ffion", "daughter") not in (await discretion.known([])).people
