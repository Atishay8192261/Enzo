"""A job that a local AI can't do goes to a company's model by itself, after one yes (ADR 0140).
The models here are scripted; a company's own steps up are in ``test_auto.py``."""

import json
import uuid
from pathlib import Path
from typing import Any

import pytest

from enzo.agent.leaving import NAME
from enzo.agent.loop import TurnDone, TurnOutcome, run_turn
from enzo.agent.service import ConversationService
from enzo.brain import Message, ProviderConnectionError, ToolCall
from enzo.brain.companies import COMPANIES_FILE, Companies
from enzo.brain.config import BrainsConfig
from enzo.brain.fake import ScriptedBrain
from enzo.brain.router import CantSeeImagesError, Router, routes_as
from enzo.images import ImageStore
from enzo.store.repository import Store
from tests.agent import tools as t
from tests.agent.test_local_ai_down import ATTIC, MAC, WORDS, one, say
from tests.images.pictures import photo

SEES = {"max_edge": 1024, "patch": 32, "max_patches": 1024, "source": "t"}
SAY = Message.assistant


def calls(name: str, **args: Any) -> Message:
    call = ToolCall(id=uuid.uuid4().hex, name=name, arguments_json=json.dumps(args))
    return SAY(tool_calls=(call,))


def fails() -> Message:
    """A step that fails, each time with other words, so that it is not taken for a repeat."""
    return calls("boom", value=uuid.uuid4().hex)


class Rig:
    def __init__(
        self, store: Store, folder: Path, said: bool | None = None, **scripts: list[Any]
    ) -> None:
        self.store, self.brains = store, {n: ScriptedBrain(s) for n, s in scripts.items()}
        config = BrainsConfig.model_validate(
            {
                "brains": {
                    "gpt": one("gpt", vision="v"),
                    "mac": one("mac", MAC),
                    "big": one("big", ATTIC, tier="powerful"),
                },
                "vision": {"v": SEES},
            }
        )
        self.images = ImageStore(folder / "images")
        self.companies = Companies(folder)
        if said is not None:
            self.companies.save(allowed=said)
        self.router = Router(
            config,
            build=lambda c: self.brains[c.model],
            available=lambda c: c.model in self.brains,
            images=self.images,
            companies=self.companies,
        )
        self.svc = ConversationService(store, self.router, t.registry(), images=self.images)

    def asked(self, name: str) -> int:
        return len(self.brains[name].calls)

    async def answer(self, chat: uuid.UUID, card: TurnOutcome, *, yes: bool) -> TurnOutcome:
        (request,) = card.pending
        await self.svc.decide(chat, request.id, approved=yes)
        done = [e async for e in await self.svc.resume(chat)][-1]
        assert isinstance(done, TurnDone)
        return done.outcome


async def test_it_asks_once_then_the_company_finishes_and_the_chat_stays_local(
    store: Store, tmp_path: Path
) -> None:
    mac = [SAY("Hi."), fails(), fails(), fails(), SAY("Yes?"), fails(), fails(), fails()]
    rig = Rig(store, tmp_path, mac=mac, gpt=[SAY("Done."), SAY("Again.")])
    chat = await store.create_conversation(brain="mac")
    await say(rig.svc, chat, "hello")
    card = (await say(rig.svc, chat, "do it")).outcome
    assert (card.stop, rig.asked("gpt")) == ("approval_pending", 0)
    assert "connected company's AI" in (card.pending[0].summary or "")
    done = await rig.answer(chat, card, yes=True)
    assert (done.stop, done.text) == ("final_answer", "Done.")
    assert Companies(tmp_path).read() is True
    sent = rig.brains["gpt"].calls[0].messages
    assert [m.text.partition("[")[0] for m in sent if m.role == "user"] == ["hello", "do it"]
    assert NAME not in str(sent)  # and not Enzo's own question
    info = await store.conversation(chat)
    assert info is not None
    assert info.routes_as.startswith(routes_as(str(chat), "mac"))
    assert (await say(rig.svc, chat, "thanks")).outcome.text == "Yes?"  # the pick is the chat's
    # The next job goes up with no question, in any chat.
    other = await store.create_conversation(brain="mac")
    assert (await say(rig.svc, other, "do it")).outcome.text == "Again."


async def test_a_no_is_kept_and_nothing_leaves(store: Store, tmp_path: Path) -> None:
    mac = [fails(), fails(), fails(), SAY("I could not."), fails(), fails(), fails(), SAY("No.")]
    rig = Rig(store, tmp_path, mac=mac, gpt=[])
    chat = await store.create_conversation(brain="mac")
    card = (await say(rig.svc, chat, "do it")).outcome
    assert (await rig.answer(chat, card, yes=False)).text == "I could not."
    assert (await say(rig.svc, chat, "again")).outcome.text == "No."  # not asked again
    assert rig.asked("gpt") == 0


async def test_the_words_of_one_that_gives_up_are_not_kept(store: Store, tmp_path: Path) -> None:
    gave_up = [fails(), SAY("I could not.")]
    for said, text in ((True, "Done."), (False, "I could not.")):
        rig = Rig(store, tmp_path, said, mac=gave_up, gpt=[SAY("Done.")])
        chat = await store.create_conversation(brain="mac")
        turn = await rig.svc.send(chat, "do it")
        events = [type(e).__name__ async for e in turn]
        assert ("Unsaid" in events) is said
        kept = [m.text for m in await store.history(chat) if m.role == "assistant" and m.text]
        assert kept == [text]


async def test_a_helper_that_cannot_ask_stays_local(store: Store, tmp_path: Path) -> None:
    for said, text in ((None, "I could not."), (True, "Done.")):
        rig = Rig(store, tmp_path / str(said), said, mac=[fails(), SAY("I could not.")],
            gpt=[SAY("Done.")])  # fmt: skip
        ask = [Message.user("do it")]
        turn = run_turn(rig.router, t.registry(), ask, override="mac", cards=False)
        done = [e async for e in turn][-1]
        assert isinstance(done, TurnDone)
        assert done.outcome.text == text


async def test_a_local_ai_that_is_down_is_the_same_case(store: Store, tmp_path: Path) -> None:
    down = ProviderConnectionError("refused", provider="mac", model="mac")
    rig = Rig(store, tmp_path, mac=[down, down, down, down], gpt=[SAY("Here."), SAY("Too.")])
    chat = await store.create_conversation(brain="mac")
    card = (await say(rig.svc, chat, "hi")).outcome
    assert card.stop == "approval_pending"
    assert (await rig.answer(chat, card, yes=True)).text == "Here."
    assert (await say(rig.svc, chat, "and now?")).outcome.text == "Too."  # by itself
    rig.companies.save(allowed=False)  # changed in Settings
    assert (await say(rig.svc, chat, "and now?")).outcome.text == WORDS


async def test_a_chat_on_auto_stays_local_after_its_first_job_went_up(
    store: Store, tmp_path: Path
) -> None:
    down = ProviderConnectionError("refused", provider="mac", model="mac")
    rig = Rig(store, tmp_path, said=True, mac=[down, SAY("Mine.")], gpt=[SAY("Here.")])
    chat = await store.create_conversation(brain="mac")
    assert (await say(rig.svc, chat, "hi")).outcome.text == "Here."
    await store.set_brain(chat, None)
    fork = await store.fork(chat)
    assert (await say(rig.svc, chat, "and now?")).outcome.text == "Mine."
    copy = await store.conversation(fork)
    assert copy is not None
    assert rig.router.plan("streaming", affinity=copy.routes_as).primary == "mac"


def test_a_chat_stays_with_its_company_when_only_the_stronger_model_answered() -> None:
    firm = {n: one(n, provider="firm") for n in ("blind", "sees")}
    config = BrainsConfig.model_validate({"brains": {**firm, "gpt": one("gpt")}})
    router = Router(config, available=lambda _: True)
    for chat in map(str, range(20)):  # a new chat may start with either
        plan = router.plan("streaming", affinity=routes_as(chat, "=blind", "firm"))
        assert plan.primary in firm


def test_a_model_that_has_another_companys_name_does_not_get_its_chats() -> None:
    both = {"gpt": one("gpt", provider="firm"), "firm": one("other"), "mac": one("mac", MAC)}
    router = Router(BrainsConfig.model_validate({"brains": both}), available=lambda _: True)
    for chat in map(str, range(20)):
        for had in (["firm"], ["firm", "mac"]):  # and a local AI's chat that went there on a yes
            assert router.plan("streaming", affinity=routes_as(chat, *had)).primary == "gpt"


async def test_a_yes_taken_back_holds_for_a_job_that_waits(store: Store, tmp_path: Path) -> None:
    mac = [fails(), fails(), fails(), SAY("I could not.")]
    rig = Rig(store, tmp_path, said=True, mac=mac, gpt=[calls("send_email", value="x")])
    chat = await store.create_conversation(brain="mac")
    card = (await say(rig.svc, chat, "send it")).outcome
    rig.companies.save(allowed=False)
    assert (await rig.answer(chat, card, yes=False)).text == "I could not."
    assert rig.asked("gpt") == 1


@pytest.mark.parametrize("brain", ["mac", None])
async def test_a_photo_that_a_local_ai_cannot_see_is_the_same_case(
    store: Store, tmp_path: Path, brain: str | None
) -> None:
    rig = Rig(store, tmp_path, mac=[SAY("Hi."), SAY("Me again.")], gpt=[SAY("A boat.")])
    chat = await store.create_conversation(brain="mac")
    await say(rig.svc, chat, "hello")
    await store.set_brain(chat, brain)
    kept = rig.images.keep(photo(300, 200), source="file")
    card = (await say(rig.svc, chat, "what is this?", images=(kept.id,))).outcome
    assert (await rig.answer(chat, card, yes=True)).text == "A boat."
    assert (await say(rig.svc, chat, "thanks")).outcome.text == "Me again."
    rig.companies.save(allowed=False)
    with pytest.raises(CantSeeImagesError):
        await say(rig.svc, chat, "and this?", images=(kept.id,))


async def test_a_stronger_local_model_comes_first_and_needs_no_yes(
    store: Store, tmp_path: Path
) -> None:
    rig = Rig(store, tmp_path, mac=[fails(), fails(), fails()], big=[SAY("Done.")], gpt=[])
    chat = await store.create_conversation(brain="mac")
    assert (await say(rig.svc, chat, "do it")).outcome.text == "Done."


async def test_a_job_that_waited_for_a_yes_goes_on_with_the_stronger_model(
    store: Store, tmp_path: Path
) -> None:
    send = calls("send_email", value="to a@b.c")
    mac = [fails(), fails(), fails()]
    rig = Rig(store, tmp_path, said=True, mac=mac, gpt=[send, SAY("Sent.")])
    chat = await store.create_conversation(brain="mac")
    card = (await say(rig.svc, chat, "send it")).outcome
    assert card.pending[0].tool == "send_email"
    assert (await rig.answer(chat, card, yes=True)).text == "Sent."


async def test_a_model_cannot_ask_the_question_itself(store: Store, tmp_path: Path) -> None:
    rig = Rig(store, tmp_path, said=False, mac=[calls(NAME), SAY("Ok.")], gpt=[])
    chat = await store.create_conversation(brain="mac")
    assert (await say(rig.svc, chat, "hi")).outcome.stop == "final_answer"
    assert rig.companies.read() is False


def test_the_answer_is_kept_and_a_broken_file_is_no_yes(tmp_path: Path) -> None:
    assert Companies(tmp_path).read() is None
    Companies(tmp_path).save(allowed=False)
    assert Companies(tmp_path).read() is False
    for broken in ("{", "[]", '{"companies": "yes"}', "{}"):
        (tmp_path / COMPANIES_FILE).write_text(broken)
        assert Companies(tmp_path).read() is None
