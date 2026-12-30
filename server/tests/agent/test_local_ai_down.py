"""A chat with a local AI stays on this computer when that AI does not answer (ADR 0137): the user
decides whether a company gets it, by picking another model."""

import uuid
from typing import Any

import pytest

from enzo.agent.loop import TurnDone
from enzo.agent.service import ConversationService, TurnMeta
from enzo.brain import Message, ProviderConnectionError, ProviderServerError
from enzo.brain.config import BrainConfig, BrainsConfig
from enzo.brain.fake import ScriptedBrain
from enzo.brain.provider import BrainProvider
from enzo.brain.router import LocalAwayError, Router, routes_as
from enzo.schedule.bus import Bus
from enzo.store.repository import Store
from enzo.subagents import HelperStore, Subagents
from tests.agent import tools as t


def one(model: str, url: str | None = None, **more: Any) -> dict[str, Any]:
    return {
        "api": "openai-responses", "model": model, "api_key_env": "K", "tier": "balanced",
        "provider": model, "base_url": url, **more,
    }  # fmt: skip


MAC, ATTIC = "http://127.0.0.1:11434/v1", "http://attic.local:8000/v1"
#: Two companies, and two local ones.
CATALOGUE = BrainsConfig.model_validate(
    {
        "brains": {
            "gpt": one("gpt"),
            "grok": one("grok", "https://api.x.ai/v1"),
            "mac": one("mac", MAC),
            "attic": one("attic", ATTIC),
        }
    }
)
DOWN = ProviderConnectionError("refused", provider="mac", model="mac")
WORDS = (
    "Your local AI (mac) didn't answer. Nothing was sent to a company.\n"
    "Start it and send again, or pick another model: this chat then goes to that company."
)


def router(brains: dict[str, BrainProvider], connected: set[str]) -> Router:
    return Router(
        CATALOGUE, build=lambda c: brains[c.model], available=lambda c: c.model in connected
    )


def never(_c: BrainConfig) -> BrainProvider:
    pytest.fail("planning asks no model")


@pytest.mark.parametrize(
    ("url", "local"),
    [
        (MAC, True),
        ("http://localhost:1234/v1", True),
        ("http://[::1]:1234/v1", True),
        ("http://192.168.1.20:8000/v1", True),
        ("http://100.90.1.2:8000/v1", True),  # a private network over the internet (Tailscale)
        (ATTIC, True),
        ("http://ollama:11434/v1", True),
        (None, False),
        ("https://api.x.ai/v1", False),
        ("https://8.8.8.8/v1", False),
        ("https://localhost.example.com/v1", False),
        ("https://127.0.0.1.example.com/v1", False),
    ],
)
def test_a_local_ai_is_known_by_its_address(url: str | None, local: bool) -> None:
    assert BrainConfig.model_validate(one("m", url)).local is local


def test_only_a_local_model_stands_in_for_a_local_one() -> None:
    every = Router(CATALOGUE, build=never, available=lambda _c: True)
    assert every.plan("streaming", override="mac").fallback == "attic"
    assert every.plan("streaming", affinity=routes_as("c", "mac")).fallback == "attic"
    assert every.plan("streaming", override="gpt").fallback is not None  # as before
    alone = Router(CATALOGUE, build=never, available=lambda c: c.model != "attic")
    assert alone.plan("streaming", override="mac").fallback is None
    assert alone.plan("streaming", affinity=routes_as("c", "mac")).fallback is None
    assert alone.plan("light", affinity=routes_as("c", "mac")).fallback is None


def test_a_local_ai_that_is_not_connected_any_more_is_not_replaced() -> None:
    companies = Router(CATALOGUE, build=never, available=lambda c: c.model in {"gpt", "grok"})
    for company in ("mac", "removed-from-the-list"):
        for pick in (None, "balanced"):  # a strength is no company
            with pytest.raises(LocalAwayError):
                companies.plan("streaming", override=pick, affinity=routes_as("c", company))
    assert companies.plan("streaming", override="gpt", affinity="c@mac").primary == "gpt"
    # A company that signed out: the chat goes on with who is left, as before.
    grok = Router(CATALOGUE, build=never, available=lambda c: c.model == "grok")
    assert grok.plan("streaming", affinity=routes_as("c", "gpt")).primary == "grok"


async def say(svc: ConversationService, chat: uuid.UUID, words: str, **more: Any) -> TurnDone:
    done = [e async for e in await svc.send(chat, words, TurnMeta(timezone="UTC"), **more)][-1]
    assert isinstance(done, TurnDone)
    return done


@pytest.mark.parametrize("pick", ["mac", None])
@pytest.mark.parametrize("error", [DOWN, ProviderServerError("500", provider="m", model="m")])
async def test_the_chat_stays_until_the_user_picks_another_model(
    store: Store, pick: str | None, error: Any
) -> None:
    gpt = ScriptedBrain([Message.assistant("Now I know it.")])
    mac = ScriptedBrain([Message.assistant("Noted."), error, Message.assistant("Back.")])
    svc = ConversationService(store, router({"gpt": gpt, "mac": mac}, {"gpt", "mac"}), t.registry())
    chat = await store.create_conversation(brain="mac")
    await say(svc, chat, "only for you")
    await store.set_brain(chat, pick)
    down = (await say(svc, chat, "and now?")).outcome
    assert (down.stop, down.failure, down.text) == ("brain_failure", error.kind, WORDS)
    assert gpt.calls == []
    assert (await say(svc, chat, "again")).outcome.text == "Back."  # it was started
    assert gpt.calls == []
    await store.set_brain(chat, "gpt")  # the user's yes, for this chat and this company
    assert (await say(svc, chat, "go on")).outcome.text == "Now I know it."
    assert "only for you" in "".join(m.text for m in gpt.calls[0].messages)


async def test_with_nobody_there_nothing_goes_out(store: Store) -> None:
    gpt, mac = ScriptedBrain([]), ScriptedBrain([Message.assistant("Noted."), DOWN])
    svc = ConversationService(store, router({"gpt": gpt, "mac": mac}, {"gpt", "mac"}), t.registry())
    chat = await store.create_conversation(brain="mac")
    await say(svc, chat, "only for you")
    await store.set_brain(chat, None)
    done = (await say(svc, chat, "the weekly look", origin="schedule")).outcome
    assert (done.stop, done.failure) == ("brain_failure", "connection")  # an outage: it goes on
    assert gpt.calls == []


async def test_what_belongs_to_the_chat_stays_too(store: Store) -> None:
    """A helper, the one that reads included, works in a chat of its own."""
    gpt = ScriptedBrain([])
    mac = ScriptedBrain([Message.assistant("Noted."), DOWN])
    svc = ConversationService(store, router({"gpt": gpt, "mac": mac}, {"gpt", "mac"}), t.registry())
    chat = await store.create_conversation(brain="mac")
    await say(svc, chat, "only for you")
    await store.set_brain(chat, None)
    helpers = Subagents(svc, HelperStore(store.engine), Bus())
    helper = await helpers._chat_of(chat, "Reading")
    assert (await say(svc, helper, "look at this")).outcome.failure == "connection"
    assert gpt.calls == []


async def test_a_company_that_is_down_is_told_as_before(store: Store) -> None:
    down = ProviderServerError("busy", provider="gpt", model="gpt")
    brains: dict[str, BrainProvider] = {"gpt": ScriptedBrain([down]), "mac": ScriptedBrain([DOWN])}
    svc = ConversationService(store, router(brains, {"gpt", "mac"}), t.registry())
    chat = await store.create_conversation(brain="gpt")
    text = (await say(svc, chat, "hi")).outcome.text
    assert text.startswith("I could not get an answer: ")
