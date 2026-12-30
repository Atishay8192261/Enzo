"""Changing the model in the middle of a chat (ADR 0136): what the next one is really sent.

Models are scripted; what each company would get on the wire is built by Enzo's own adapters."""

import asyncio
import json
import uuid
from pathlib import Path
from typing import Any

import pytest

from enzo.agent.loop import ApprovalNeeded, TurnDone
from enzo.agent.service import ConversationService
from enzo.brain import Message, NativePart, TextPart, ToolCall
from enzo.brain.adapters.anthropic_brain import to_wire_messages
from enzo.brain.adapters.openai_brain import to_wire_input
from enzo.brain.config import BrainConfig, BrainsConfig
from enzo.brain.fake import ScriptedBrain
from enzo.brain.provider import BrainProvider
from enzo.brain.router import CantSeeImagesError, Router
from enzo.images import ImageStore
from enzo.store.repository import Store
from tests.agent import tools as t
from tests.images.pictures import photo

VISION = {"max_edge": 1024, "patch": 32, "max_patches": 1024, "source": "t"}
SECRET = "the-old-models-hidden-thinking"


def catalogue() -> BrainsConfig:
    def one(api: str, model: str, provider: str, **more: Any) -> dict[str, Any]:
        base = {"base_url": "http://127.0.0.1:9/v1"} if provider == "local" else {}
        return {
            "api": api, "model": model, "provider": provider, "api_key_env": "K",
            "tier": "balanced", **base, **more,
        }  # fmt: skip

    return BrainsConfig.model_validate(
        {
            "brains": {
                "gpt": one("openai-responses", "m-gpt", "openai", vision="v"),
                "claude": one("anthropic", "m-claude", "anthropic", vision="v"),
                "local": one("openai-responses", "m-local", "local"),
            },
            "vision": {"v": VISION},
        }
    )


def gpt(text: str = "", *calls: ToolCall) -> Message:
    """A reply as OpenAI gives it: with its own items, hidden thinking first."""
    output: list[dict[str, Any]] = [{"type": "reasoning", "id": "rs", "encrypted_content": SECRET}]
    if text:
        output.append({"type": "message", "role": "assistant", "content": [{"text": text}]})
    output += [
        {"type": "function_call", "call_id": c.id, "name": c.name, "arguments": c.arguments_json}
        for c in calls
    ]
    said = (TextPart(text=text),) if text else ()
    native = NativePart(provider="openai", payload={"output": output})
    return Message(role="assistant", parts=(native, *said, *calls))


def call(name: str, value: str, n: str) -> ToolCall:
    return ToolCall(id=n, name=name, arguments_json=json.dumps({"value": value}))


class Chat:
    def __init__(self, store: Store, tmp_path: Path, *connected: str, **scripts: list[Any]) -> None:
        self.store = store
        self.brains = {f"m-{n}": ScriptedBrain(s, provider=n) for n, s in scripts.items()}
        self.connected = set(connected or ("openai", "anthropic", "local"))

        def build(c: BrainConfig) -> BrainProvider:
            return self.brains[c.model]

        self.images = ImageStore(tmp_path)
        router = Router(
            catalogue(),
            build=build,
            available=lambda c: c.provider_name in self.connected,
            images=self.images,
        )
        router.companies.save(allowed=False)  # as in Settings; what a yes does: ADR 0139's tests
        self.svc = ConversationService(store, router, t.registry(), images=self.images)
        self.id = uuid.UUID(int=0)

    async def start(self, model: str | None) -> None:
        self.id = await self.store.create_conversation()
        await self.pick(model)

    async def pick(self, model: str | None) -> None:
        await self.store.set_brain(self.id, model)

    async def say(self, words: str, *images: str) -> list[Any]:
        return [e async for e in await self.svc.send(self.id, words, images=images)]

    def got(self, name: str, n: int = -1) -> list[Message]:
        return list(self.brains[f"m-{name}"].calls[n].messages)


async def test_the_next_model_gets_the_whole_chat_without_the_old_ones_thinking(
    store: Store, tmp_path: Path
) -> None:
    chat = Chat(
        store,
        tmp_path,
        gpt=[
            gpt("", call("step", "table for four", "call_1")),
            gpt("Booked. Still open: the cake."),
            gpt("Back again."),
        ],
        claude=[Message.assistant("Noted.")],
        local=[Message.assistant("Yes.")],
    )
    await chat.start("gpt")
    await chat.say("My sister Mia is allergic to nuts. Book the table.")
    await chat.pick("claude")
    await chat.say("What is left?")
    await chat.pick("local")
    await chat.say("And for whom?")
    for wire in (
        json.dumps(to_wire_messages(chat.got("claude"))),
        json.dumps(to_wire_input(chat.got("local"), "local")),
    ):
        assert "allergic to nuts" in wire
        assert "table for four" in wire  # what the tool was asked
        assert "did table for four" in wire  # and what it answered
        assert "Still open: the cake." in wire
        assert SECRET not in wire
    assert "Noted." in json.dumps(to_wire_input(chat.got("local"), "local"))
    # Back: its own thinking is there again, and so is what the others said.
    await chat.pick("gpt")
    await chat.say("Thanks")
    wire = json.dumps(to_wire_input(chat.got("gpt"), "openai"))
    assert SECRET in wire
    assert "Noted." in wire
    assert "Yes." in wire


async def test_back_on_auto_the_chat_goes_on_with_the_company_that_has_it(
    store: Store, tmp_path: Path
) -> None:
    for _ in range(6):  # wherever its id alone would send it
        chat = Chat(
            store, tmp_path, gpt=[gpt("one")], claude=[Message.assistant(x) for x in ("two", "3")]
        )
        chat.connected = {"openai", "anthropic"}
        await chat.start("gpt")
        await chat.say("a")
        await chat.pick("claude")
        await chat.say("b")
        await chat.pick(None)
        assert (await chat.say("c"))[-1].outcome.stop == "final_answer"
        assert len(chat.brains["m-claude"].calls) == 2


async def test_a_waiting_yes_is_kept_and_the_new_model_goes_on(
    store: Store, tmp_path: Path
) -> None:
    chat = Chat(
        store,
        tmp_path,
        gpt=[gpt("", call("send_email", "to Mia", "call_1"))],
        claude=[Message.assistant("Sent, by the other one's plan.")],
    )
    await chat.start("gpt")
    asks = next(e for e in await chat.say("Write to Mia") if isinstance(e, ApprovalNeeded))
    await chat.pick("claude")
    assert t.ran == []
    await chat.svc.decide(chat.id, asks.request.id, approved=True)
    done = [e async for e in await chat.svc.resume(chat.id)][-1]
    assert isinstance(done, TurnDone)
    assert t.ran == [("send_email", "to Mia")]  # once, as the card showed it
    wire = json.dumps(to_wire_messages(chat.got("claude")))
    assert "Write to Mia" in wire
    assert '"tool_use_id": "call_1"' in wire


async def test_a_change_while_enzo_works_waits_for_the_next_message(
    store: Store, tmp_path: Path
) -> None:
    chat = Chat(
        store,
        tmp_path,
        gpt=[gpt("", call("step", "one", "call_1")), gpt("done")],
        claude=[Message.assistant("hello")],
    )
    await chat.start("gpt")
    stream = await chat.svc.send(chat.id, "go")
    working = asyncio.create_task(_all(stream))
    async with asyncio.timeout(5):
        while not t.ran:  # noqa: ASYNC110 - the tool has no event of its own
            await asyncio.sleep(0.01)
    await chat.pick("claude")
    assert (await working)[-1].outcome.text == "done"
    await chat.say("next")
    assert "did one" in json.dumps(to_wire_messages(chat.got("claude")))


async def _all(stream: Any) -> list[Any]:
    return [e async for e in stream]


async def test_an_earlier_photo_does_not_close_the_chat_to_a_model_that_cannot_see(
    store: Store, tmp_path: Path
) -> None:
    """Every message after the change failed: the chat still held a photo from before."""
    chat = Chat(
        store, tmp_path, gpt=[gpt("A blue boat.")], local=[Message.assistant(x) for x in "ab"]
    )
    kept = chat.images.keep(photo(300, 200), source="file")
    await chat.start("gpt")
    await chat.say("what is this?", kept.id)
    await chat.pick("local")
    assert (await chat.say("what colour was it?"))[-1].outcome.stop == "final_answer"
    sent = chat.got("local")
    assert not any(m.images for m in sent)
    wire = json.dumps(to_wire_input(sent, "local"))
    assert "A blue boat." in wire
    assert kept.id in wire  # it is told that there was a photo, and that it cannot see it
    assert "cannot see" in wire
    # A photo sent now is still refused before anything is saved.
    before = len(await store.history(chat.id))
    with pytest.raises(CantSeeImagesError):
        await chat.say("and this?", kept.id)
    assert len(await store.history(chat.id)) == before
    # Signed out of everything that sees, Auto goes on too.
    chat.connected = {"local"}
    await chat.pick(None)
    assert (await chat.say("still there?"))[-1].outcome.stop == "final_answer"


async def test_on_auto_a_chat_with_a_photo_goes_to_a_model_that_sees(
    store: Store, tmp_path: Path
) -> None:
    chat = Chat(store, tmp_path, gpt=[gpt("A boat."), gpt("Blue.")])
    chat.connected = {"openai", "local"}
    kept = chat.images.keep(photo(300, 200), source="file")
    await chat.start(None)
    await chat.say("what is this?", kept.id)
    await chat.say("which colour?")
    assert any(m.images for m in chat.got("gpt"))


async def test_an_old_photo_does_not_take_the_chat_from_the_company_that_has_it(
    store: Store, tmp_path: Path
) -> None:
    """All that was said to the local model since then went to the company that sees photos."""
    chat = Chat(
        store,
        tmp_path,
        gpt=[gpt("A boat."), gpt("Blue.")],
        local=[Message.assistant(x) for x in "ab"],
    )
    chat.connected = {"openai", "local"}
    kept = chat.images.keep(photo(300, 200), source="file")
    await chat.start("gpt")
    await chat.say("what is this?", kept.id)
    await chat.pick("local")
    await chat.say("only for you")
    await chat.pick(None)
    await chat.say("go on")
    assert len(chat.brains["m-local"].calls) == 2
    with pytest.raises(CantSeeImagesError):  # a photo sent now is no yes to that company either
        await chat.say("and this?", kept.id)
    await chat.pick("gpt")
    await chat.say("and this?", kept.id)
    assert len(chat.brains["m-gpt"].calls) == 2


async def test_a_picked_strength_does_not_take_it_away_for_an_old_photo_either(
    store: Store, tmp_path: Path
) -> None:
    """The company that has the chat has a model of that strength; another only sees photos too."""
    chat = Chat(store, tmp_path, gpt=[gpt("A boat.")], local=[Message.assistant(x) for x in "ab"])
    chat.connected = {"openai", "local"}
    kept = chat.images.keep(photo(300, 200), source="file")
    await chat.start("gpt")
    await chat.say("what is this?", kept.id)
    await chat.pick("local")
    await chat.say("only for you")
    await chat.pick("balanced")
    await chat.say("go on")
    assert len(chat.brains["m-local"].calls) == 2
