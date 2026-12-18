"""A one-time sign-in card (Hark gap 2): the user types the details on the card, the gateway
holds them in memory, and the approved step takes them once. They never enter the chat."""

import uuid
from typing import Any

import httpx2
from pydantic import BaseModel, ConfigDict, SecretStr

from enzo.agent.service import ConversationService
from enzo.brain import Message, ToolCall
from enzo.brain.config import BrainConfig
from enzo.brain.fake import ScriptedBrain
from enzo.brain.provider import BrainProvider
from enzo.brain.router import Router
from enzo.browser.held import ASK_TOOL, HOLD_S, HeldSignIns, held_key, login_card
from enzo.config import Settings
from enzo.context import current_conversation
from enzo.gateway.app import create_app
from enzo.store.repository import Store
from enzo.tools import ToolRegistry, tool
from enzo.tools.registry import Prepared
from tests.gateway.test_api import config, events, new_conversation

PASSWORD = "hunter2-secret"


class Ask(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password_ref: str
    username_hint: str | None = None
    site: str | None = None
    seen: str | None = None


class Filled(BaseModel):
    filled: str


class Fake:
    """The step as the browser builds it, without a browser: it records what it was given."""

    def __init__(self) -> None:
        self.held: HeldSignIns | None = None
        self.filled: list[tuple[str, str]] = []

    def registry(self) -> ToolRegistry:
        async def prepare(args: Ask) -> Prepared[Ask]:
            pinned = args.model_copy(update={"site": "https://shop.test", "seen": "field-1"})
            return Prepared(pinned, summary="Sign in to https://shop.test")

        @tool(name=ASK_TOOL, description="Sign in once.", requires_approval=True, prepare=prepare)
        async def ask(args: Ask) -> Filled:
            assert self.held is not None
            chat = current_conversation()
            key = held_key(str(chat), args.model_dump()) if chat is not None else None
            typed = self.held.take(key) if key is not None else None
            if typed is None:
                msg = "the details were not received"
                raise RuntimeError(msg)
            self.filled.append(typed)
            return Filled(filled=args.password_ref)

        return ToolRegistry([ask])


def gateway(store: Store, fake: Fake, brain: BrainProvider) -> httpx2.AsyncClient:
    def build(_c: BrainConfig) -> BrainProvider:
        return brain

    svc = ConversationService(
        store, Router(config(), build=build, available=lambda _c: True), fake.registry()
    )
    app = create_app(Settings(env="test", api_token=SecretStr("t")), service=svc)
    fake.held = app.state.held_sign_ins
    return httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app),
        base_url="http://enzo",
        headers={"Authorization": "Bearer t"},
    )


def scripted() -> ScriptedBrain:
    call = ToolCall(
        id="c1", name=ASK_TOOL, arguments_json='{"password_ref": "e3", "username_hint": "ann"}'
    )
    return ScriptedBrain([Message.assistant(tool_calls=(call,)), Message.assistant("signed in")])


async def ask(c: httpx2.AsyncClient) -> tuple[str, dict[str, Any]]:
    cid = await new_conversation(c)
    got = events((await c.post(f"/conversations/{cid}/turns", json={"message": "sign in"})).text)
    (card,) = [d for k, d in got if k == "approval_needed"]
    return cid, card


async def test_thecard0_signs_in_with_typed_details_once(store: Store) -> None:
    fake = Fake()
    async with gateway(store, fake, scripted()) as c:
        cid, card = await ask(c)
        assert card["login"] == {"site": "https://shop.test", "username_hint": "ann"}
        # A reopened chat shows the same card.
        (listed,) = (await c.get(f"/conversations/{cid}")).json()["pending_approvals"]
        assert listed["login"] == card["login"]
        url = f"/conversations/{cid}/approvals/{card['id']}"

        # A plain yes gives the step nothing to fill.
        assert (await c.post(url, json={"approved": True})).status_code == 409
        answered = await c.post(f"{url}/login", json={"username": "ann", "password": PASSWORD})
        assert answered.status_code == 204
        assert fake.held is not None
        assert len(fake.held) == 1

        resumed = (await c.post(f"/conversations/{cid}/resume")).text
        assert fake.filled == [("ann", PASSWORD)]
        assert len(fake.held) == 0  # taken once
        assert "signed in" in resumed
        # The typed details are nowhere in the chat.
        chat = (await c.get(f"/conversations/{cid}/messages")).text
        assert PASSWORD not in chat
        assert PASSWORD not in resumed

        # The card is answered: a second answer is refused and holds nothing.
        again = await c.post(f"{url}/login", json={"username": "ann", "password": PASSWORD})
        assert again.status_code == 409
        assert len(fake.held) == 0


async def test_declining_thecard0_holds_nothing(store: Store) -> None:
    fake = Fake()
    async with gateway(store, fake, scripted()) as c:
        cid, card = await ask(c)
        url = f"/conversations/{cid}/approvals/{card['id']}"
        assert (await c.post(url, json={"approved": False})).status_code == 204
        await c.post(f"/conversations/{cid}/resume")
        assert fake.filled == []
        assert fake.held is not None
        assert len(fake.held) == 0


async def test_only_a_waiting_sign_incard0_takes_details(store: Store) -> None:
    fake = Fake()
    async with gateway(store, fake, scripted()) as c:
        cid, card0 = await ask(c)
        ghost = await c.post(
            f"/conversations/{cid}/approvals/appr_ghost/login", json={"password": PASSWORD}
        )
        assert ghost.status_code == 409
        other = await c.post(
            f"/conversations/{uuid.uuid4()}/approvals/appr_ghost/login", json={"password": PASSWORD}
        )
        assert other.status_code == 404
        empty = await c.post(
            f"/conversations/{cid}/approvals/{card0['id']}/login", json={"password": ""}
        )
        assert empty.status_code == 422
        assert fake.held is not None
        assert len(fake.held) == 0


def test_held_details_are_taken_once_and_expire() -> None:
    now = [0.0]
    held = HeldSignIns(clock=lambda: now[0])
    key = ("chat", "https://shop.test", "field-1")
    held.hold(key, "ann", PASSWORD)
    assert held.take(("chat", "https://shop.test", "field-2")) is None  # another field
    assert held.take(key) == ("ann", PASSWORD)
    assert held.take(key) is None
    held.hold(key, "ann", PASSWORD)
    now[0] = HOLD_S + 1
    assert held.take(key) is None
    assert len(held) == 0


def test_the_key_andcard0_need_the_pinned_site() -> None:
    assert held_key("chat", {"site": "https://a.test", "seen": "x"}) == (
        "chat",
        "https://a.test",
        "x",
    )
    assert held_key("chat", {"site": "https://a.test"}) is None
    assert held_key("chat", {"site": "", "seen": "x"}) is None
    assert login_card("send_email", {"site": "https://a.test"}) is None
    assert login_card(ASK_TOOL, {"site": "https://a.test", "username_hint": ""}) == {
        "site": "https://a.test",
        "username_hint": None,
    }
