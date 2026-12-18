"""A one-time sign-in (Hark gap 2), on real Chrome and the test shop's sign-in page: the user types
the details on the card, the step fills them once and keeps neither. The brain never sees them."""

import uuid

import pytest

from enzo.browser.held import ASK_TOOL, HeldSignIns, held_key
from enzo.browser.session import Browsers, BrowserToolError, PageView
from enzo.browser.tools import AskSignInParams, browser_tools
from enzo.context import conversation_var
from enzo.tools.registry import Tool
from tests.browser.helpers import ref
from tests.browser.shop import Running

USERNAME = "ada@example.com"
PASSWORD = "pw-" + "q" * 10


def ask_tool(browsers: Browsers, held: HeldSignIns) -> Tool[AskSignInParams, PageView]:
    (found,) = [t for t in browser_tools(browsers, None, None, held) if t.name == ASK_TOOL]
    return found


async def on_login_page(browsers: Browsers, shop: Running) -> tuple[str, str, str]:
    """A task on the sign-in page: its chat and the refs of its Email and Password fields."""
    conversation = uuid.uuid4()
    conversation_var.set(str(conversation))
    session = await browsers.start(conversation, "sign in", [shop.url], f"{shop.url}/login")
    page = (await session.view()).page
    return str(conversation), ref(page, "textbox", "Email"), ref(page, "textbox", "Password")


async def prepared(
    tool: Tool[AskSignInParams, PageView], user: str | None, password: str
) -> AskSignInParams:
    assert tool.prepare is not None
    ready = await tool.prepare(
        AskSignInParams(password_ref=password, username_ref=user, username_hint=USERNAME)
    )
    return ready.args


def answer(held: HeldSignIns, chat: str, args: AskSignInParams) -> None:
    key = held_key(chat, args.model_dump())
    assert key is not None
    held.hold(key, USERNAME, PASSWORD)


async def test_the_typed_details_fill_both_fields_once_and_stay_hidden(
    browsers: Browsers, shop: Running
) -> None:
    held = HeldSignIns()
    tool = ask_tool(browsers, held)
    assert tool.requires_approval
    chat, user, password = await on_login_page(browsers, shop)
    args = await prepared(tool, user, password)
    assert args.site == shop.url
    assert args.seen
    assert args.username_hint == USERNAME
    session = browsers.get(uuid.UUID(chat))
    assert await session.page.input_value("input[name=pw]") == ""  # nothing before the answer

    answer(held, chat, args)
    view = await tool.handler(args)
    assert await session.page.input_value("input[name=email]") == USERNAME
    assert await session.page.input_value("input[name=pw]") == PASSWORD
    assert shop.record.sign_ins == []  # Enter was not pressed
    assert len(held) == 0  # taken once
    assert PASSWORD not in view.model_dump_json()
    assert USERNAME not in view.model_dump_json()

    # A second run has nothing to fill: the user is asked again.
    with pytest.raises(BrowserToolError, match="ask the user again"):
        await tool.handler(args)


async def test_without_an_answer_nothing_is_filled(browsers: Browsers, shop: Running) -> None:
    held = HeldSignIns()
    tool = ask_tool(browsers, held)
    chat, user, password = await on_login_page(browsers, shop)
    args = await prepared(tool, user, password)
    # Details held for another chat are not used here.
    answer(held, str(uuid.uuid4()), args)
    with pytest.raises(BrowserToolError, match="ask the user again"):
        await tool.handler(args)
    session = browsers.get(uuid.UUID(chat))
    assert await session.page.input_value("input[name=email]") == ""
    assert await session.page.input_value("input[name=pw]") == ""


async def test_a_page_that_changed_after_the_card_is_not_filled(
    browsers: Browsers, shop: Running
) -> None:
    held = HeldSignIns()
    tool = ask_tool(browsers, held)
    chat, user, password = await on_login_page(browsers, shop)
    args = await prepared(tool, user, password)
    session = browsers.get(uuid.UUID(chat))
    await session.page.evaluate("document.querySelector('input[name=pw]').type = 'text'")
    answer(held, chat, args)
    with pytest.raises(BrowserToolError, match="changed since"):
        await tool.handler(args)
    assert await session.page.input_value("input[name=pw]") == ""
    assert len(held) == 0  # the details are dropped either way


async def test_prepare_needs_a_hidden_password_field(browsers: Browsers, shop: Running) -> None:
    tool = ask_tool(browsers, HeldSignIns())
    _chat, user, _password = await on_login_page(browsers, shop)
    with pytest.raises(BrowserToolError, match="not a password field"):
        await prepared(tool, None, user)  # the email box
