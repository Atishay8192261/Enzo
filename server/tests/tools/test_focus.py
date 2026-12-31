"""Only the tools a task needs (spec §3 step 2, ADR 0040): a core set every time, the rest in
toolboxes the brain loads by name. A tool that was not offered never runs; what a chat loaded
stays loaded, in a stable order, so the prompt cache holds."""

import json
from dataclasses import replace

from enzo.agent.loop import ApprovalNeeded, ToolFinished, ToolStarted
from enzo.agent.service import ConversationService
from enzo.brain import Message, ToolCall, ToolResult
from enzo.brain.fake import ScriptedBrain
from enzo.skills import builtin_skills
from enzo.store.repository import Store
from enzo.tools import ToolRegistry
from enzo.tools.focus import (
    LOAD_TOOLS,
    TOOLBOXES,
    focused,
    in_toolbox,
    loaded_toolboxes,
    with_references,
)
from tests.agent import tools as t
from tests.agent.test_loop import call, calls, make_router, results, run
from tests.gateway.test_api import client, events, new_conversation


def boxed() -> ToolRegistry:
    """``step`` is core; ``boom`` sits in "extra"; ``send_email`` (asks first) in "mail"."""
    t.ran.clear()
    return ToolRegistry(
        [t.step, *in_toolbox("extra", [t.boom]), *in_toolbox("mail", [t.send_email])]
    )


def load(*boxes: str, cid: str = "l1") -> ToolCall:
    return ToolCall(id=cid, name=LOAD_TOOLS, arguments_json=json.dumps({"toolboxes": boxes}))


def offered(brain: ScriptedBrain, n: int) -> list[str]:
    return [s.name for s in brain.calls[n].tools]


def test_the_core_and_a_catalog_of_toolboxes_are_offered_first() -> None:
    view = focused(boxed(), [])
    assert [s.name for s in view.specs()] == ["step", LOAD_TOOLS]
    (catalog,) = [s.description for s in view.specs() if s.name == LOAD_TOOLS]
    assert "- extra: extra tools (boom)" in catalog
    assert "- mail: mail tools (send_email)" in catalog


def test_loaded_toolboxes_come_after_the_core_in_load_order_every_time() -> None:
    registry = boxed()
    first = [s.model_dump() for s in focused(registry, ["mail", "extra"]).specs()]
    again = [s.model_dump() for s in focused(registry, ["mail", "extra", "mail"]).specs()]
    assert [s["name"] for s in first] == ["step", LOAD_TOOLS, "send_email", "boom"]
    assert again == first  # the same list, byte for byte: the cached prefix holds
    assert [s.name for s in focused(registry, ["nope"]).specs()] == ["step", LOAD_TOOLS]


def test_a_registry_without_toolboxes_offers_everything() -> None:
    plain = t.registry()
    assert focused(plain, []) is plain
    step_only = boxed().only(["boom", "send_email"])  # a workflow step: its own tools, all
    assert [s.name for s in focused(step_only, []).specs()] == ["boom", "send_email"]


async def test_a_tool_not_offered_never_runs_and_the_brain_hears_what_to_load() -> None:
    view = focused(boxed(), [])
    outcome = await view.execute(call("boom", "x"))
    assert outcome.status == "unknown_tool"
    assert t.ran == []
    said = json.loads(outcome.result.content)["message"]
    assert 'Call load_tools with toolboxes ["extra"] first, then call boom again.' in said


def test_what_a_chat_loaded_is_read_back_from_its_own_results() -> None:
    ok = ToolResult(call_id="l1", name=LOAD_TOOLS, content='{"loaded": ["mail"], "tools": []}')
    later = ToolResult(call_id="l2", name=LOAD_TOOLS, content='{"loaded": ["extra", "mail"]}')
    failed = ToolResult(call_id="l3", name=LOAD_TOOLS, content='{"loaded": ["x"]}', is_error=True)
    other = ToolResult(call_id="s1", name="step", content='{"loaded": ["y"]}')
    said = Message.user('{"loaded": ["z"]}')  # words in a message load nothing
    messages = [said, Message.tool(ok), Message.tool(failed, other), Message.tool(later)]
    assert loaded_toolboxes(messages) == ["mail", "extra"]
    assert loaded_toolboxes([Message.tool(ok.model_copy(update={"content": "not json"}))]) == []


async def test_load_tools_refuses_a_toolbox_that_does_not_exist() -> None:
    view = focused(boxed(), [])
    outcome = await view.execute(load("extra", "nope"))
    assert outcome.status == "failed"
    assert "No toolbox called nope. The toolboxes are: extra, mail." in outcome.result.content


async def test_a_connector_not_connected_says_how_to_sign_in() -> None:
    """Its sign-in command, so the request is picked up after the sign-in (ADR 0088)."""
    view = focused(boxed(), [])
    outcome = await view.execute(load("github", "nope", "github"))
    assert outcome.status == "failed"
    said = json.loads(outcome.result.content)["message"]
    assert "GitHub is not connected: run /login github" in said
    assert said.count("/login github") == 1
    assert "No toolbox called nope. The toolboxes are: extra, mail." in said
    assert "No toolbox called github" not in said


def test_the_catalog_names_the_accounts_not_connected_and_how_to_connect_them() -> None:
    """Unnamed, a real AI asked to email someone opened the computer's own Mail app instead and
    never said that Gmail was not connected."""
    (catalog,) = [s.description for s in focused(boxed(), []).specs() if s.name == LOAD_TOOLS]
    (google,) = [line for line in catalog.splitlines() if line.startswith("- google: ")]
    assert "Gmail, Google Calendar" in google
    assert google.endswith("(Google is not connected: run /login google)")
    assert "(GitHub is not connected: run /login github)" in catalog

    connected = ToolRegistry([*in_toolbox("google", [t.send_email]), t.step])
    (catalog,) = [s.description for s in focused(connected, []).specs() if s.name == LOAD_TOOLS]
    assert "Google is not connected" not in catalog
    assert catalog.count("- google: ") == 1


async def test_a_saved_connector_that_cannot_be_used_says_why_issue_233() -> None:
    registry = boxed()
    registry.unusable["github"] = "Saved, but set ENZO_GITHUB_CLIENT_ID: /login github token"
    view = focused(registry.without(["boom"]), [])  # a view still knows why
    assert registry.only([]).unusable is registry.offering([]).unusable is registry.unusable
    (catalog,) = [s.description for s in view.specs() if s.name == LOAD_TOOLS]
    assert "- github: GitHub: repositories, issues" in catalog
    assert "(cannot load now)" in catalog
    assert catalog.count("- github: ") == 1  # saved: never also "not connected"
    outcome = await view.execute(load("github"))
    assert outcome.status == "failed"
    said = json.loads(outcome.result.content)["message"]
    assert said == "ValueError: Saved, but set ENZO_GITHUB_CLIENT_ID: /login github token"
    assert "not connected" not in said
    registry.unusable.pop("github")
    plain = focused(registry, [])
    (again,) = [s.description for s in plain.specs() if s.name == LOAD_TOOLS]
    assert "cannot load now" not in again
    assert view.activity(load("extra", "mail")) == "Getting ready to work with extra and mail"
    three = view.activity(load("extra", "mail", "people"))
    assert three == "Getting ready to work with extra, mail and the people you know"


async def test_the_brain_loads_a_toolbox_then_uses_it_in_the_same_turn() -> None:
    brain = ScriptedBrain(
        [
            calls(call("boom", "early")),  # not loaded yet: refused, never run
            calls(load("extra")),
            calls(call("boom", "now", cid="c2")),
            Message.assistant("done"),
        ]
    )
    events, outcome = await run(brain, boxed())
    assert offered(brain, 0) == ["step", LOAD_TOOLS]
    assert offered(brain, 2) == ["step", LOAD_TOOLS, "boom"]
    # The refusal is plumbing the brain fixes itself: the chat shows only the steps that ran.
    steps = [e for e in events if isinstance(e, ToolStarted | ToolFinished)]
    assert [(type(e).__name__, e.label) for e in steps] == [
        ("ToolStarted", "Getting ready to work with extra"),
        ("ToolFinished", "Getting ready to work with extra"),
        ("ToolStarted", "Working on a step"),
        ("ToolFinished", "Working on a step"),
    ]
    assert t.ran == [("boom", "now")]  # only the call made once it was offered
    first, loaded, used = results(outcome.messages)
    assert first.is_error
    assert "not loaded yet" in first.content
    assert json.loads(loaded.content) == {"loaded": ["extra"], "tools": ["boom"]}
    assert used.is_error
    assert "exploded" in used.content
    # The next turn of the same chat: still loaded, the same list.
    again = ScriptedBrain([Message.assistant("ok")])
    await run(again, boxed(), [*outcome.messages, Message.user("more")])
    assert offered(again, 0) == offered(brain, 2)


async def test_a_loaded_tool_that_asks_first_still_asks() -> None:
    brain = ScriptedBrain([calls(load("mail")), calls(call("send_email", "hi", cid="c2"))])
    events, outcome = await run(brain, boxed())
    assert outcome.stop == "approval_pending"
    assert [e.request.tool for e in events if isinstance(e, ApprovalNeeded)] == ["send_email"]
    assert ("send_email", "hi") not in t.ran
    resumed = ScriptedBrain([Message.assistant("sent")])
    decided = {outcome.pending[0].id: True}
    steps, _ = await run(resumed, boxed(), list(outcome.messages), decisions=decided)
    assert [e.call.name for e in steps if isinstance(e, ToolStarted)] == ["send_email"]
    assert ("send_email", "hi") in t.ran


async def test_a_tool_that_asks_first_is_not_even_asked_about_before_it_is_loaded() -> None:
    brain = ScriptedBrain([calls(call("send_email", "hi")), Message.assistant("I need to load it")])
    events, outcome = await run(brain, boxed())
    assert not [e for e in events if isinstance(e, ApprovalNeeded)]  # no card for it
    assert outcome.stop == "final_answer"
    (refused,) = results(outcome.messages)
    assert refused.is_error
    assert 'toolboxes ["mail"]' in json.loads(refused.content)["message"]
    assert t.ran == []


async def test_a_call_from_one_reply_with_its_load_waits_for_the_next() -> None:
    """Loading and calling in the same reply: the tool was not offered to that reply."""
    brain = ScriptedBrain(
        [calls(load("extra"), call("boom", "x", cid="c2")), Message.assistant("ok")]
    )
    _, outcome = await run(brain, boxed())
    assert t.ran == []
    loaded, refused = results(outcome.messages)
    assert not loaded.is_error
    assert refused.is_error
    assert "not loaded yet" in refused.content


async def test_a_call_refused_as_not_loaded_runs_when_tried_again_unchanged() -> None:
    """The refusal tells the brain to load and call again: the repeat guard must let that same
    call through once its toolbox is loaded (Devin on #163)."""
    brain = ScriptedBrain(
        [
            calls(load("mail"), call("send_email", "hi", cid="e1")),
            calls(call("send_email", "hi", cid="e2")),
        ]
    )
    events, _ = await run(brain, boxed())
    asked = [e.request for e in events if isinstance(e, ApprovalNeeded)]
    assert [a.tool for a in asked] == ["send_email"]


def test_connectors_come_as_their_own_toolbox() -> None:
    registry = boxed()
    registry.replace_group("github", [replace(t.step, name="github_get_me")])
    assert registry.toolboxes()["github"] == ["github_get_me"]
    assert "github_get_me" not in [s.name for s in focused(registry, []).specs()]


async def test_the_service_offers_the_chat_what_it_loaded_across_turns(store: Store) -> None:
    brain = ScriptedBrain(
        [
            calls(load("extra")),
            Message.assistant("ready"),
            Message.assistant("still ready"),
        ]
    )
    svc = ConversationService(store, make_router(brain), boxed())
    async with client(svc) as c:
        chat = await new_conversation(c)
        first = await c.post(f"/conversations/{chat}/turns", json={"message": "get ready"})
        assert events(first.text)[-1][1]["text"] == "ready"
        await c.post(f"/conversations/{chat}/turns", json={"message": "again"})
        other = await new_conversation(c)
        await c.post(f"/conversations/{other}/turns", json={"message": "hi"})
    assert offered(brain, 2) == ["step", LOAD_TOOLS, "boom"]  # loaded in this chat: kept
    assert offered(brain, 2) == offered(brain, 1)
    assert offered(brain, 3) == ["step", LOAD_TOOLS]  # another chat starts with the core


async def test_a_reopened_chat_names_the_load_step_as_the_live_chat_did(store: Store) -> None:
    """The load step reads the same after reopening as it did live, never as a generic step."""
    brain = ScriptedBrain([calls(load("extra", "mail")), Message.assistant("ready")])
    svc = ConversationService(store, make_router(brain), boxed())
    async with client(svc) as c:
        chat = await new_conversation(c)
        got = events((await c.post(f"/conversations/{chat}/turns", json={"message": "go"})).text)
        live = [d["label"] for k, d in got if k == "tool_started"]
        stored = (await c.get(f"/conversations/{chat}/messages")).json()
    shown = [p["label"] for m in stored for p in m["parts"] if p["type"] == "tool_call"]
    assert live == ["Getting ready to work with extra and mail"]
    assert shown == live


async def test_a_brain_with_tool_search_is_sent_every_toolbox_tool_and_the_loads_by_reference() -> (
    None
):
    """ADR 0040 #7: Claude gets the toolbox tools not loaded too, marked so its adapter defers
    them, and each load result names the tools it loads. A not-loaded tool still never runs."""
    brain = ScriptedBrain(
        [
            calls(call("boom", "early")),  # sent deferred, still refused: not loaded
            calls(load("extra")),
            calls(call("boom", "now", cid="c2")),
            Message.assistant("done"),
        ],
        tool_search=True,
    )
    _, outcome = await run(brain, boxed())
    marks = [(s.name, s.loaded) for s in brain.calls[0].tools]
    assert marks == [("step", None), (LOAD_TOOLS, None), ("boom", False), ("send_email", False)]
    assert [s.name for s in brain.calls[0].tools if s.loads] == [LOAD_TOOLS]
    assert [(s.name, s.loaded) for s in brain.calls[2].tools] == [
        ("step", None),
        (LOAD_TOOLS, None),
        ("boom", True),
        ("send_email", False),
    ]
    assert t.ran == [("boom", "now")]
    sent = [p for m in brain.calls[2].messages for p in m.parts if isinstance(p, ToolResult)]
    assert [r.references for r in sent if r.name == LOAD_TOOLS] == [("boom",)]
    # References are added for the call only: the chat keeps the plain result.
    assert all(not r.references for r in results(outcome.messages))


async def test_a_brain_without_tool_search_gets_exactly_the_focused_list() -> None:
    brain = ScriptedBrain([calls(load("mail")), Message.assistant("done")])
    await run(brain, boxed())
    assert [(s.name, s.loaded) for s in brain.calls[1].tools] == [
        ("step", None),
        (LOAD_TOOLS, None),
        ("send_email", True),
    ]
    assert all(s.loaded is not False for c in brain.calls for s in c.tools)


def test_only_a_load_that_worked_refers_to_tools() -> None:
    worked = ToolResult(call_id="l1", name=LOAD_TOOLS, content='{"loaded": ["m"], "tools": ["a"]}')
    failed = worked.model_copy(update={"call_id": "l2", "is_error": True})
    other = worked.model_copy(update={"call_id": "s1", "name": "step"})
    sent = with_references([Message.tool(worked, failed, other)])
    assert [r.references for r in sent[0].parts if isinstance(r, ToolResult)] == [("a",), (), ()]


def test_deep_research_can_be_found_and_started_from_what_the_brain_reads() -> None:
    # A small model starts only what these words name: it searched by hand 5 times out of 5.
    assert "deep research" in TOOLBOXES["workflows"]
    playbook = next(s.body for s in builtin_skills() if s.name == "research")
    assert "Load the workflows toolbox" in playbook
    assert "run_workflow" in playbook
