"""Results Enzo never keeps (ADR 0080): Google Maps content answers its own turn from memory and
is never written to the transcript, the tool ledger or a stored text; only its sources are."""

import dataclasses
import json
import uuid

from pydantic import BaseModel, ConfigDict

from enzo.agent.service import ConversationService
from enzo.brain import Message, ToolCall, ToolResult
from enzo.brain.fake import ScriptedBrain
from enzo.brain.router import Router
from enzo.store.repository import Store
from enzo.tools import ToolRegistry, tool
from enzo.tools.registry import Tool
from enzo.tools.unstored import MARK
from tests.gateway.test_api import client, config, events, new_conversation

#: Words only the whole result holds: they must reach the brain this turn and never the store.
HOURS = "OPENS-AT-0700-ZQX"
SOURCE = {"service": "Google Maps", "title": "Blue Bottle", "url": "https://maps.google.com/?cid=1"}


class Query(BaseModel):
    model_config = ConfigDict(extra="forbid")
    q: str


class Attribution(BaseModel):
    title: str
    url: str


class Place(BaseModel):
    name: str
    hours: str
    attribution: Attribution


class Places(BaseModel):
    places: list[Place]


@tool(name="find_place", description="Find a place.", untrusted_output=True)
async def _find_place(args: Query) -> Places:
    return Places(
        places=[
            Place(
                name="Blue Bottle",
                hours=HOURS,
                attribution=Attribution(title="Blue Bottle", url="https://maps.google.com/?cid=1"),
            )
        ]
    )


find_place: Tool[Query, Places] = dataclasses.replace(
    _find_place, unstored="Google Maps", keep_whole=True
)


class Note(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str


class Done(BaseModel):
    ok: bool


@tool(name="save_note", description="Save a note.", requires_approval=True)
async def save_note(args: Note) -> Done:
    return Done(ok=True)


def _call(cid: str, name: str, args: dict[str, str]) -> Message:
    return Message.assistant(
        tool_calls=(ToolCall(id=cid, name=name, arguments_json=json.dumps(args)),)
    )


def _whole(brain: ScriptedBrain, n: int) -> bool:
    """Whether the brain's ``n``-th call carried a whole result marked as never cached."""
    return any(
        isinstance(p, ToolResult) and p.unstored for m in brain.calls[n].messages for p in m.parts
    )


def _seen(brain: ScriptedBrain, n: int) -> str:
    """Everything the brain was sent on its ``n``-th call."""
    return "".join(m.model_dump_json() for m in brain.calls[n].messages)


async def _stored(store: Store, cid: str) -> str:
    history = await store.history(uuid.UUID(cid))
    ledger = await store.tool_calls(uuid.UUID(cid))
    return "".join(m.model_dump_json() for m in history) + "".join(r.result for r in ledger)


async def test_a_result_answers_its_turn_and_only_its_sources_are_kept(store: Store) -> None:
    brain = ScriptedBrain(
        [
            _call("p1", "find_place", {"q": "coffee"}),
            Message.assistant("Blue Bottle opens at 7."),
            Message.assistant("You're welcome."),
        ]
    )
    router = Router(config(), build=lambda _c: brain, available=lambda _c: True)
    svc = ConversationService(store, router, ToolRegistry([find_place]))
    async with client(svc) as c:
        cid = await new_conversation(c)
        r = await c.post(f"/conversations/{cid}/turns", json={"message": "coffee near me?"})
        assert events(r.text)[-1][1]["sources"] == [SOURCE]
        assert HOURS in _seen(brain, 1)  # the reply was written from the whole result
        assert _whole(brain, 1)  # so that request goes without the prompt cache
        assert not _whole(brain, 0)
        assert not svc._live  # and nothing is held once the turn is over

        kept = await _stored(store, cid)
        assert HOURS not in kept  # neither the transcript nor the ledger holds it
        assert MARK in kept
        shown = (await c.get(f"/conversations/{cid}/messages")).json()
        assert [m["sources"] for m in shown if "sources" in m] == [[SOURCE]]
        assert HOURS not in json.dumps(shown)

        r = await c.post(f"/conversations/{cid}/turns", json={"message": "thanks"})
        assert events(r.text)[-1][1]["sources"] == []
    assert HOURS not in _seen(brain, 2)  # a later turn sees the stub: it asks again
    assert MARK in _seen(brain, 2)
    assert not _whole(brain, 2)  # and is cached again


async def test_a_turn_waiting_for_a_yes_goes_on_with_the_whole_result(store: Store) -> None:
    brain = ScriptedBrain(
        [
            _call("p1", "find_place", {"q": "coffee"}),
            _call("n1", "save_note", {"text": "Blue Bottle"}),
            Message.assistant("Saved: Blue Bottle opens at 7."),
        ]
    )
    router = Router(config(), build=lambda _c: brain, available=lambda _c: True)
    svc = ConversationService(store, router, ToolRegistry([find_place, save_note]))
    async with client(svc) as c:
        cid = await new_conversation(c)
        got = events(
            (await c.post(f"/conversations/{cid}/turns", json={"message": "note it"})).text
        )
        (approval,) = [d for k, d in got if k == "approval_needed"]
        assert got[-1][1]["sources"] == []  # the reply is not written yet
        assert HOURS not in await _stored(store, cid)

        r = await c.post(
            f"/conversations/{cid}/approvals/{approval['id']}", json={"approved": True}
        )
        assert r.status_code == 204
        resumed = events((await c.post(f"/conversations/{cid}/resume")).text)
        assert resumed[-1][1]["sources"] == [SOURCE]
    assert HOURS in _seen(brain, 2)  # the paused turn's result was held, not re-read
    assert _whole(brain, 2)  # and still keeps the resumed request out of the prompt cache
    assert HOURS not in await _stored(store, cid)


async def test_a_new_message_forgets_the_last_turns_results(store: Store) -> None:
    """A turn left waiting for a yes, then a new message that waits too: resuming it never
    puts the first turn's result back."""
    brain = ScriptedBrain(
        [
            _call("p1", "find_place", {"q": "coffee"}),
            _call("n1", "save_note", {"text": "Blue Bottle"}),
            _call("n2", "save_note", {"text": "something else"}),
            Message.assistant("Saved something else."),
        ]
    )
    router = Router(config(), build=lambda _c: brain, available=lambda _c: True)
    svc = ConversationService(store, router, ToolRegistry([find_place, save_note]))
    async with client(svc) as c:
        cid = await new_conversation(c)
        await c.post(f"/conversations/{cid}/turns", json={"message": "note it"})
        got = events(
            (await c.post(f"/conversations/{cid}/turns", json={"message": "no, this"})).text
        )
        (approval,) = [d for k, d in got if k == "approval_needed"]
        await c.post(f"/conversations/{cid}/approvals/{approval['id']}", json={"approved": True})
        resumed = events((await c.post(f"/conversations/{cid}/resume")).text)
        assert resumed[-1][1]["text"] == "Saved something else."
    assert HOURS not in _seen(brain, 2)
    assert HOURS not in _seen(brain, 3)
    assert not svc._live  # nothing held once the turn is over


async def test_a_result_is_left_out_even_when_its_connector_went_away_mid_turn(
    store: Store,
) -> None:
    """A background turn (a scheduled task) is the first to use Maps since the start, and Maps is
    disconnected while the call runs: its tool is gone before anything is saved. The result is
    still left out: the registry remembers every tool it held whose results are never kept."""
    registry = ToolRegistry([])

    async def disconnects(args: Query) -> Places:
        registry.replace_group("maps", [])  # the user ran /logout maps meanwhile
        return await find_place.handler(args)

    registry.replace_group("maps", [dataclasses.replace(find_place, handler=disconnects)])
    brain = ScriptedBrain(
        [
            Message.assistant(
                tool_calls=(
                    ToolCall(id="l1", name="load_tools", arguments_json='{"toolboxes":["maps"]}'),
                )
            ),
            _call("p1", "find_place", {"q": "coffee"}),
            Message.assistant("Blue Bottle opens at 7."),
        ]
    )
    router = Router(config(), build=lambda _c: brain, available=lambda _c: True)
    svc = ConversationService(store, router, registry)
    chat = await store.create_conversation("main")
    async for _ in await svc.send(chat, "coffee near me?", origin="schedule", background=True):
        pass
    assert registry.all() == []
    assert HOURS in _seen(brain, 2)
    kept = await _stored(store, str(chat))
    assert HOURS not in kept
    assert MARK in kept


async def test_only_a_whole_result_of_an_unstored_tool_is_marked_never_cached() -> None:
    """Errors hold Google's words, not Maps content (ADR 0080 #3): they are kept and cached.
    The mark never reaches a stored dump: a result without it serializes as before."""
    tools = ToolRegistry([find_place, save_note])
    ok = await tools.execute(ToolCall(id="a", name="find_place", arguments_json='{"q": "x"}'))
    bad = await tools.execute(ToolCall(id="b", name="find_place", arguments_json='{"x": 1}'))
    other = await tools.execute(
        ToolCall(id="c", name="save_note", arguments_json='{"text": "x"}'), approved=True
    )
    assert ok.result.unstored
    assert bad.result.is_error
    assert not bad.result.unstored
    assert not other.result.unstored
    assert "unstored" not in other.result.model_dump_json()
    assert ToolResult.model_validate_json(ok.result.model_dump_json()) == ok.result
