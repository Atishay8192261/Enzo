"""A chat with a local AI stays on this computer when that AI does not answer (ADR 0137): the user
decides whether a company gets it, by picking another model."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from enzo.agent.loop import TurnDone
from enzo.agent.service import ConversationService, TurnMeta
from enzo.brain import Message, ProviderConnectionError, ProviderServerError
from enzo.brain.config import BrainConfig, BrainsConfig
from enzo.brain.fake import ScriptedBrain
from enzo.brain.provider import BrainProvider
from enzo.brain.router import CantSeeImagesError, LocalAwayError, Router, routes_as
from enzo.context import conversation_var
from enzo.schedule import Bus, FinishedTasks, Schedule
from enzo.schedule.tasks import TaskRunner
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
WORDS = "Your local AI didn't answer. Start it or pick another model."


def router(brains: dict[str, BrainProvider], connected: set[str]) -> Router:
    made = Router(
        CATALOGUE, build=lambda c: brains[c.model], available=lambda c: c.model in connected
    )
    made.companies.save(allowed=False)  # the user said no (ADR 0140)
    return made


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


async def test_a_local_model_that_only_stood_in_keeps_the_chat_here_too(store: Store) -> None:
    every = Router(CATALOGUE, build=never, available=lambda c: c.model != "mac")
    for _ in range(8):  # a new chat goes to the company its id chooses: try several
        attic = ScriptedBrain([Message.assistant("Noted.")])
        both = router({"mac": ScriptedBrain([DOWN]), "attic": attic}, {"mac", "attic"})
        svc = ConversationService(store, both, t.registry())
        chat = await store.create_conversation(brain="mac")
        await say(svc, chat, "only for you")
        await store.set_brain(chat, None)
        info = await store.conversation(chat)
        assert info is not None
        plan = every.plan("streaming", affinity=info.routes_as)
        assert (plan.primary, plan.fallback) == ("attic", None)


async def test_a_company_that_is_down_is_told_as_before(store: Store) -> None:
    down = ProviderServerError("busy", provider="gpt", model="gpt")
    brains: dict[str, BrainProvider] = {"gpt": ScriptedBrain([down]), "mac": ScriptedBrain([DOWN])}
    svc = ConversationService(store, router(brains, {"gpt", "mac"}), t.registry())
    chat = await store.create_conversation(brain="gpt")
    text = (await say(svc, chat, "hi")).outcome.text
    assert text.startswith("I could not get an answer: ")


def test_a_strength_the_user_picks_is_no_yes_to_a_company() -> None:
    """The company's stronger model got the whole chat while the local one was there."""
    brains = {
        "gpt": one("gpt", tier="powerful"), "grok": one("grok", "https://api.x.ai/v1"),
        "mac": one("mac", MAC),
    }  # fmt: skip
    every = Router(
        BrainsConfig.model_validate({"brains": brains}), build=never, available=lambda _c: True
    )
    assert every.plan("streaming", override="powerful", affinity="c@mac").primary == "mac"
    assert every.plan("streaming", override="powerful", affinity="c@grok").primary == "gpt"


@pytest.mark.parametrize("after", ["gpt", None, "balanced"])
async def test_the_company_the_user_picks_is_the_only_one_that_gets_the_chat(
    store: Store, after: str | None
) -> None:
    """It did not answer, at once or later in the chat, and another company got the chat."""
    busy = ProviderServerError("busy", provider="gpt", model="gpt")
    gpt, grok = ScriptedBrain([busy, Message.assistant("Yes."), busy, busy]), ScriptedBrain([])
    mac = ScriptedBrain([Message.assistant("Noted."), Message.assistant("Here.")])
    connected = {"gpt", "grok", "mac"}
    svc = ConversationService(
        store, router({"gpt": gpt, "grok": grok, "mac": mac}, connected), t.registry()
    )
    chat = await store.create_conversation(brain="mac")
    await say(svc, chat, "only for you")
    await store.set_brain(chat, "gpt")
    assert (await say(svc, chat, "go on")).outcome.text == "Here."  # its own local model may
    assert (await say(svc, chat, "go on")).outcome.text == "Yes."
    fork = await store.fork(chat)
    connected.remove("mac")
    for each in (chat, fork):
        await store.set_brain(each, after)
        assert (await say(svc, each, "go on")).outcome.stop == "brain_failure"
    assert grok.calls == []


def test_a_photo_goes_to_the_local_model_that_sees() -> None:
    """In one of two chats it was refused, because a company was asked first."""
    vision = {"v": {"max_edge": 1024, "patch": 32, "max_patches": 1024, "source": "t"}}
    brains = {"gpt": one("gpt", vision="v"), "mac": one("mac", MAC)}
    seeing = brains | {"attic": one("attic", ATTIC, vision="v")}
    for each, primary in ((seeing, "attic"), (brains, None)):
        config = BrainsConfig.model_validate({"brains": each, "vision": vision})
        some = Router(config, build=never, available=lambda _c: True)
        for n in range(20):
            chat = routes_as(f"c{n}", "mac")
            if primary:
                assert some.plan("streaming", affinity=chat, vision=True).primary == primary
            else:
                with pytest.raises(CantSeeImagesError, match=r"^mac can't see images\. "):
                    some.plan("streaming", affinity=chat, vision=True)


def test_a_name_that_a_local_model_shares_with_a_company_is_no_yes() -> None:
    brains = {"gpt": one("gpt", provider="openai"), "mac": one("mac", MAC, provider="openai")}
    both = Router(
        BrainsConfig.model_validate({"brains": brains}), build=never, available=lambda _c: True
    )
    assert both.plan("streaming", affinity="c@openai").primary == "mac"
    assert both.plan("streaming", override="gpt", affinity="c@openai").primary == "gpt"


async def test_work_that_a_chat_asked_for_starts_with_its_local_model(store: Store) -> None:
    """A task has a chat of its own, which went to whichever company its id chose."""
    mac = ScriptedBrain([Message.assistant("Noted.")])
    svc = ConversationService(store, router({"mac": mac}, {"gpt", "mac"}), t.registry())
    chat = await store.create_conversation(brain="mac")
    schedule = Schedule(store.engine)
    token = conversation_var.set(str(chat))
    try:
        job = await schedule.schedule_task(
            "look at it", at=datetime.now(UTC) + timedelta(days=1), timezone="UTC"
        )
    finally:
        conversation_var.reset(token)
    await say(svc, chat, "only for you")
    tasks = TaskRunner(schedule, svc, Bus(), FinishedTasks())
    task = await store.conversation(await tasks._chat_for(job))
    assert task is not None
    assert task.routes_as == routes_as(str(chat), "mac")
