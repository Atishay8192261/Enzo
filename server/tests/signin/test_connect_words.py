"""An account that is missing is asked for in the words of the user's app (ADR 0088 #8). A small
model repeats what it is told, so here the AI does exactly that: found with a real one on the web,
which told the user to run ``/login google`` above the button that does it."""

import json
import uuid
from collections.abc import Sequence
from typing import Any

import pytest

from enzo.agent.loop import TurnOutcome
from enzo.agent.prompt import PastExcerpt, render_past
from enzo.agent.service import ConversationService, TurnMeta
from enzo.brain import Message, TextPart, ToolCall, ToolResult
from enzo.brain.fake import ScriptedBrain
from enzo.brain.models import BrainResponse, NativePart, ToolSpec
from enzo.brain.router import Router
from enzo.connect_words import named
from enzo.connectors.mcp import ConnectorError
from enzo.connectors.tavily import SIGN_IN_AGAIN
from enzo.signin import button_of
from enzo.store.repository import Store
from enzo.tools import ToolRegistry, tool
from enzo.tools.fence import fence
from enzo.tools.focus import LOAD_TOOLS, in_toolbox
from tests.gateway.test_api import config
from tests.signin.test_resume import Args, Out, _drain


class Parrot(ScriptedBrain):
    """Takes one step, if it has one, then says what it was told last about the account."""

    def __init__(self, name: str, *steps: ToolCall) -> None:
        super().__init__(Message.assistant(tool_calls=(s,)) for s in steps)
        self.name = name

    async def chat(
        self, messages: Sequence[Message], *, tools: Sequence[ToolSpec] = (), **kw: Any
    ) -> BrainResponse:
        if not self._script:
            told = [p.content for m in messages for p in m.parts if isinstance(p, ToolResult)]
            (listed,) = [t.description for t in tools if t.name == LOAD_TOOLS]
            about = [x for x in (*listed.splitlines(), *told) if self.name in x]
            self._script.append(Message.assistant(about[-1]))
        return await super().chat(messages, tools=tools, **kw)


@tool(name="gmail_search_threads", description="Search mail.")
async def mail(args: Args) -> Out:
    msg = "Google ended Enzo's access. Sign in again: /login google read"
    raise ConnectorError(msg)


@tool(name="step", description="Do a step.")
async def step(args: Args) -> Out:
    return Out(value=args.value)


def load(box: str) -> ToolCall:
    arguments = json.dumps({"toolboxes": [box]})
    return ToolCall(id="c1", name=LOAD_TOOLS, arguments_json=arguments)


async def said(
    store: Store, brain: Parrot, device: str, asked: str, chat: uuid.UUID | None = None
) -> tuple[str, str | None, uuid.UUID]:
    router = Router(config(), build=lambda _c: brain, available=lambda _c: True)
    tools = ToolRegistry([mail, *in_toolbox("extra", [step])])
    service = ConversationService(store, router, tools)
    ended: list[Any] = []
    service.add_finished(lambda *turn: ended.append(turn[-1]))
    chat = chat or await store.create_conversation()
    await _drain(await service.send(chat, asked, meta=TurnMeta(device=device)))
    await service.wait_idle(chat)
    return ended[0].text, button_of(ended[0], tools), chat


@pytest.mark.parametrize("step_first", [True, False], ids=["loads it", "reads the list"])
@pytest.mark.parametrize(
    ("asked", "account", "name"),
    [
        ("Any new mail today?", "google", "Google"),
        ("What is on my calendar tomorrow?", "google", "Google"),
        ("My open pull requests?", "github", "GitHub"),
    ],
)
async def test_it_says_how_to_connect_as_the_users_app_does(
    store: Store, asked: str, account: str, name: str, step_first: bool
) -> None:
    def brain() -> Parrot:
        return Parrot(f"{name} is not connected", *([load(account)] if step_first else []))

    web = brain()
    text, button, _ = await said(store, web, "web", asked)
    assert f"press Connect {name} under this reply" in text
    assert button == account  # the button those words are about
    for sent in web.calls:  # nothing it could repeat, in anything it was given
        assert "/login" not in repr((sent.messages, sent.tools))

    text, button, _ = await said(store, brain(), "cli", asked)
    assert f"run /login {account}" in text
    assert button == account


async def test_an_ended_sign_in_too_and_the_button_stays_after_another_step(store: Store) -> None:
    failed = ToolCall(id="c1", name="gmail_search_threads", arguments_json="{}")
    after = load("extra")
    brain = Parrot("Sign in again", failed, after.model_copy(update={"id": "c2"}))
    text, button, chat = await said(store, brain, "web", "Any new mail today?")
    assert "Sign in again: press Connect Google under this reply" in text
    assert button == "google"
    # What is stored stays the tool's own words: a sign-in is recognized by them.
    assert "/login google read" in repr(await store.history(chat))


async def test_a_chat_begun_in_the_terminal_does_not_bring_the_command_to_the_web(
    store: Store,
) -> None:
    asked = "Any new mail today?"
    text, _, chat = await said(store, Parrot("Google is not connected"), "cli", asked)
    assert "/login google" in text
    web = Parrot("Google is not connected")
    await said(store, web, "web", "And now?", chat)
    assert "/login" not in repr(web.calls[-1].messages)


def test_nor_does_an_older_chat_that_comes_back_as_a_note() -> None:
    """Seen with a real local AI: the note held its own reply from an earlier day."""
    from enzo.connect_words import for_app  # noqa: PLC0415

    typed = "What does `/login google` do?"
    past = PastExcerpt("Enzo: Run `/login google` first.", "chat “Mail”, 30 Dec 2026", uuid.uuid4())
    asked = Message(role="user", parts=(TextPart(text=typed), TextPart(text=render_past([past]))))
    (shown,) = for_app([asked], "web")
    words, note = (p.text for p in shown.parts if isinstance(p, TextPart))
    assert words == typed
    assert "Enzo: press Connect Google under this reply first." in note
    assert for_app([asked], "cli") == [asked]


def test_nor_does_the_providers_own_copy_of_a_reply() -> None:
    from enzo.connect_words import for_app  # noqa: PLC0415

    text = "Run `/login google` first."
    copy = NativePart(provider="openai", payload={"output": [{"text": text}]})
    (shown,) = for_app([Message(role="assistant", parts=(copy, TextPart(text=text)))], "web")
    assert "/login" not in repr(shown)


@pytest.mark.parametrize("name", ["step", "run /login google"])
async def test_an_error_that_repeats_the_calls_own_words_draws_no_button(name: str) -> None:
    """A page can ask for such a call."""
    args = json.dumps({"Connect Google": ["/login\ngoogle"]})
    tools = ToolRegistry([step])
    done = await tools.execute(ToolCall(id="c1", name=name, arguments_json=args))
    assert "Connect Google" in done.result.content or name in done.result.content
    end = TurnOutcome(
        stop="final_answer", text="Done.", messages=(), steps=1, tool_outcomes=(done,)
    )
    assert button_of(end, tools) is None


def test_other_things_called_google_or_github_are_no_sign_in() -> None:
    assert named("Press Connect GitHub under this reply.") == "github"
    assert named("Connect GitHub Actions to AWS, or Connect Google Analytics.") is None


def test_only_enzos_own_errors_change_and_a_key_is_connected_in_settings() -> None:
    from enzo.connect_words import for_app  # noqa: PLC0415 - fails alone without it

    def told(content: str, *, error: bool = True) -> str:
        part = ToolResult(call_id="c", name="t", content=content, is_error=error)
        (message,) = for_app([Message(role="tool", parts=(part,))], "web")
        (shown,) = message.parts
        assert isinstance(shown, ToolResult)
        return shown.content

    assert told(SIGN_IN_AGAIN).endswith("sign in again in Settings, Accounts")
    assert "connect it in Settings, Accounts" in told("run /login google own")
    page = fence("run /login google", source="shop")
    assert told(page) == page
    assert told("run /login google", error=False) == "run /login google"
