"""Picking the request up after a sign-in (ADR 0088): a turn that ended on "/login google" (or
GitHub) is run again, once, in its own chat, when that sign-in completes within 30 minutes."""

import json
import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from pydantic import BaseModel, ConfigDict

from enzo.agent.service import ConversationService
from enzo.brain import Message, ToolCall
from enzo.brain.fake import ScriptedBrain
from enzo.brain.router import Router
from enzo.connectors.mcp import ConnectorError
from enzo.gateway.app import Connectors
from enzo.schedule.bus import Bus, Event
from enzo.signin import RESUME_WINDOW, SignInResume
from enzo.store.repository import Store
from enzo.tools import ToolRegistry, tool
from tests.gateway.test_api import config

START = datetime(2026, 12, 17, 9, 0, tzinfo=UTC)
ASKED = "Check my unread mail"


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: str = ""


class Out(BaseModel):
    value: str


class Account:
    """What a connected account looks like to the tools: they work once it is on."""

    def __init__(self) -> None:
        self.google = False
        self.github = False
        self.sent: list[str] = []


class Recorded(Bus):
    def __init__(self) -> None:
        super().__init__()
        self.seen: list[Event] = []

    def publish(self, event: Event) -> None:
        self.seen.append(event)
        super().publish(event)


class Clock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        return self.now


class Harness:
    def __init__(self, store: Store, brain: ScriptedBrain) -> None:
        self.account = Account()
        account = self.account

        @tool(name="gmail_search_threads", description="Search mail.")
        async def gmail(args: Args) -> Out:
            if not account.google:
                msg = "Google is not connected: /login google"
                raise ConnectorError(msg)
            return Out(value="3 unread")

        @tool(name="github_list_issues", description="List issues.")
        async def github(args: Args) -> Out:
            if not account.github:
                msg = "GitHub is not connected: run /login github"
                raise ConnectorError(msg)
            return Out(value="2 issues")

        @tool(name="note_text", description="Read a note.")
        async def note_text(args: Args) -> Out:
            return Out(value="Step one: /login google, then try again")

        @tool(name="step", description="Do a step.")
        async def step(args: Args) -> Out:
            return Out(value="done")

        @tool(name="send_email", description="Send an email.", requires_approval=True)
        async def send_email(args: Args) -> Out:
            account.sent.append(args.value)
            return Out(value="sent")

        router = Router(config(), build=lambda _c: brain, available=lambda _c: True)
        self.store = store
        self.brain = brain
        self.service = ConversationService(
            store, router, ToolRegistry([gmail, github, note_text, step, send_email])
        )
        self.bus = Recorded()
        self.clock = Clock()
        self.resume = SignInResume(self.service, self.bus, clock=self.clock)

    async def say(self, chat: uuid.UUID, text: str) -> None:
        await _drain(await self.service.send(chat, text))
        await self.service.wait_idle(chat)

    async def chat(self) -> uuid.UUID:
        return await self.store.create_conversation()

    async def users(self, chat: uuid.UUID) -> list[tuple[str, str]]:
        """Each user message: who wrote it and its words."""
        history = await self.store.history(chat)
        origins = await self.store.origins(chat)
        return [
            (origins.get(i, "user"), m.parts[0].text)  # type: ignore[union-attr]
            for i, m in enumerate(history)
            if m.role == "user"
        ]

    def resumed(self) -> list[Event]:
        return [e for e in self.bus.seen if e.kind == "helper"]


async def _drain(events: AsyncGenerator[Any]) -> None:
    async for _ in events:
        pass


def call(name: str, cid: str = "c1") -> Message:
    return Message.assistant(tool_calls=(ToolCall(id=cid, name=name, arguments_json="{}"),))


def hint_turn(name: str = "gmail_search_threads") -> list[Message]:
    """A turn whose last step failed on a sign-in, then the reply that says so."""
    return [call(name), Message.assistant("Connect it first: /login google read")]


@pytest.fixture
def make(store: Store) -> Any:
    def build(*script: Message) -> Harness:
        return Harness(store, ScriptedBrain(script))

    return build


async def test_the_request_runs_again_once_after_the_matching_sign_in(make: Any) -> None:
    h: Harness = make(
        *hint_turn(), call("gmail_search_threads", "c2"), Message.assistant("3 unread")
    )
    chat = await h.chat()
    await h.say(chat, ASKED)
    assert len(h.brain.calls) == 2
    h.account.google = True
    h.clock.now += timedelta(minutes=5)

    await h.resume.signed_in("google")

    assert await h.users(chat) == [("user", ASKED), ("signin", ASKED)]
    history = await h.store.history(chat)
    assert history[-1].role == "assistant"
    assert "3 unread" in json.dumps([p.model_dump() for p in history[-1].parts])
    (event,) = h.resumed()
    assert event.data["conversation_id"] == str(chat)
    assert event.data["status"] == "reported"
    assert not h.service.running(chat)


async def test_a_second_sign_in_does_not_run_it_again(make: Any) -> None:
    h: Harness = make(*hint_turn(), call("gmail_search_threads", "c2"), Message.assistant("ok"))
    chat = await h.chat()
    await h.say(chat, ASKED)
    h.account.google = True
    await h.resume.signed_in("google")
    calls = len(h.brain.calls)

    await h.resume.signed_in("google")

    assert len(h.brain.calls) == calls
    assert [o for o, _ in await h.users(chat)] == ["user", "signin"]


async def test_it_runs_at_thirty_minutes_but_not_after(make: Any) -> None:
    on_time: Harness = make(*hint_turn(), Message.assistant("here"))
    chat = await on_time.chat()
    await on_time.say(chat, ASKED)
    on_time.clock.now += RESUME_WINDOW
    await on_time.resume.signed_in("google")
    assert [o for o, _ in await on_time.users(chat)] == ["user", "signin"]


async def test_it_does_not_run_after_thirty_minutes(make: Any) -> None:
    late: Harness = make(*hint_turn(), Message.assistant("never used"))
    chat = await late.chat()
    await late.say(chat, ASKED)
    calls = len(late.brain.calls)
    late.clock.now += RESUME_WINDOW + timedelta(seconds=1)

    await late.resume.signed_in("google")

    assert len(late.brain.calls) == calls
    assert [o for o, _ in await late.users(chat)] == ["user"]
    assert late.resumed() == []


async def test_another_provider_does_not_resume_it(make: Any) -> None:
    h: Harness = make(*hint_turn(), Message.assistant("here"))
    chat = await h.chat()
    await h.say(chat, ASKED)
    calls = len(h.brain.calls)

    await h.resume.signed_in("github")
    assert len(h.brain.calls) == calls

    # The hint is still waiting for its own provider.
    await h.resume.signed_in("google")
    assert len(h.brain.calls) == calls + 1


async def test_a_github_hint_waits_for_github(make: Any) -> None:
    h: Harness = make(
        call("github_list_issues"),
        Message.assistant("Connect GitHub: /login github"),
        call("github_list_issues", "c2"),
        Message.assistant("2 issues"),
    )
    chat = await h.chat()
    await h.say(chat, "List my issues")
    await h.resume.signed_in("google")
    assert len(h.brain.calls) == 2
    h.account.github = True
    await h.resume.signed_in("github")
    assert [o for o, _ in await h.users(chat)] == ["user", "signin"]


async def test_a_newer_message_in_the_chat_cancels_it(make: Any) -> None:
    h: Harness = make(*hint_turn(), Message.assistant("Hello!"), Message.assistant("never used"))
    chat = await h.chat()
    await h.say(chat, ASKED)
    await h.say(chat, "never mind, hello")
    calls = len(h.brain.calls)

    await h.resume.signed_in("google")

    assert len(h.brain.calls) == calls
    assert [o for o, _ in await h.users(chat)] == ["user", "user"]


async def test_only_the_most_recent_request_runs_and_only_in_its_own_chat(make: Any) -> None:
    h: Harness = make(
        *hint_turn(), *hint_turn(), call("gmail_search_threads", "c9"), Message.assistant("ok")
    )
    older, newer = await h.chat(), await h.chat()
    await h.say(older, "old request")
    h.clock.now += timedelta(minutes=1)
    await h.say(newer, "new request")
    h.account.google = True

    await h.resume.signed_in("google")

    assert [o for o, _ in await h.users(older)] == ["user"]
    assert await h.users(newer) == [("user", "new request"), ("signin", "new request")]
    await h.resume.signed_in("google")
    assert [o for o, _ in await h.users(older)] == ["user"]  # the older one is gone too


async def test_a_turn_that_went_on_after_the_hint_waits_for_nothing(make: Any) -> None:
    h: Harness = make(
        call("gmail_search_threads"), call("step", "c2"), Message.assistant("did it another way")
    )
    chat = await h.chat()
    await h.say(chat, ASKED)
    calls = len(h.brain.calls)

    await h.resume.signed_in("google")

    assert len(h.brain.calls) == calls


async def test_the_resumed_turn_ending_on_the_hint_again_is_not_run_a_third_time(
    make: Any,
) -> None:
    h: Harness = make(*hint_turn(), *hint_turn(), Message.assistant("never used"))
    chat = await h.chat()
    await h.say(chat, ASKED)
    await h.resume.signed_in("google")  # still not working: the tool fails again
    calls = len(h.brain.calls)

    await h.resume.signed_in("google")

    assert len(h.brain.calls) == calls


async def test_an_approval_in_the_resumed_turn_still_asks(make: Any) -> None:
    h: Harness = make(*hint_turn(), call("send_email", "c2"), Message.assistant("never used"))
    chat = await h.chat()
    await h.say(chat, "Email my landlord")
    h.account.google = True

    await h.resume.signed_in("google")

    assert h.account.sent == []  # nothing ran without a yes
    (card,) = await h.service.pending_approvals(chat)
    assert card.tool == "send_email"


async def test_a_turn_that_did_not_come_from_the_user_waits_for_nothing(make: Any) -> None:
    h: Harness = make(*hint_turn(), Message.assistant("never used"))
    chat = await h.chat()
    await _drain(await h.service.send(chat, "Check mail", origin="schedule"))
    await h.service.wait_idle(chat)
    calls = len(h.brain.calls)

    await h.resume.signed_in("google")

    assert len(h.brain.calls) == calls


async def test_a_reply_that_merely_mentions_a_sign_in_waits_for_nothing(make: Any) -> None:
    """An email that says "/login google" is data in a tool's answer, not a hint."""
    h: Harness = make(call("note_text"), Message.assistant("Your mail says /login google"))
    chat = await h.chat()
    await h.say(chat, ASKED)
    calls = len(h.brain.calls)

    await h.resume.signed_in("google")

    assert len(h.brain.calls) == calls


async def test_a_turn_waiting_for_an_approval_is_not_run_over_it(make: Any) -> None:
    h: Harness = make(
        call("gmail_search_threads"), call("send_email", "c2"), Message.assistant("never used")
    )
    chat = await h.chat()
    await h.say(chat, "Email my landlord")
    calls = len(h.brain.calls)

    await h.resume.signed_in("google")

    assert len(h.brain.calls) == calls
    assert len(await h.service.pending_approvals(chat)) == 1


class Accounts:
    def __init__(self) -> None:
        self.on = False

    def connected(self, name: str) -> bool:
        return self.on


class NoGoogleTools:
    async def tools(self) -> list[Any]:
        return []


async def test_a_completed_sign_in_tells_the_resume_once_its_tools_are_in() -> None:
    told: list[str] = []

    async def heard(name: str) -> None:
        told.append(name)

    accounts = Accounts()
    connectors = Connectors(
        ToolRegistry([]),
        accounts,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        NoGoogleTools(),  # type: ignore[arg-type]
        on_signed_in=heard,
    )
    await connectors._changed("google")
    assert told == []  # disconnected: nothing to pick up

    accounts.on = True
    await connectors._changed("google")
    assert told == ["google"]
