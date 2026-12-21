"""Sign-in from the login vault (ADR 0093): real Chrome, the real loop and the test shop's sign-in
page. The brain names a login and two fields; code types the password after the user's yes, only
on the exact site the login was saved for. The password never reaches the brain."""

import json
import logging
import uuid
from pathlib import Path

import pytest

from enzo.agent.loop import ApprovalNeeded
from enzo.brain import Message
from enzo.browser.session import Browsers, BrowserToolError, PageView
from enzo.browser.tools import SignInParams, browser_tools
from enzo.context import conversation_var
from enzo.logins import FILE, KdfParams, Login, LoginVault
from enzo.tools import ToolRegistry
from enzo.tools.registry import Tool
from tests.agent.test_loop import run
from tests.browser.helpers import PageBrain, call, calls, ref, results
from tests.browser.shop import Running

PASSPHRASE = "pass-" + "p" * 12
PASSWORD = "pw-" + "x" * 10
USERNAME = "ada@example.com"


@pytest.fixture
def logins(tmp_path: Path) -> LoginVault:
    v = LoginVault(
        tmp_path / "config" / FILE, params=KdfParams(iterations=1, lanes=1, memory_cost=8)
    )
    v.setup(PASSPHRASE)
    return v


def sign_in_tool(browsers: Browsers, logins: LoginVault) -> Tool[SignInParams, PageView]:
    (found,) = [t for t in browser_tools(browsers, None, logins) if t.name == "browser_sign_in"]
    return found


async def on_login_page(browsers: Browsers, shop: Running, path: str = "/login") -> tuple[str, str]:
    """A task on the sign-in page: the refs of its Email and Password fields."""
    conversation = uuid.uuid4()
    conversation_var.set(str(conversation))
    session = await browsers.start(conversation, "sign in", [shop.url], f"{shop.url}{path}")
    page = (await session.view()).page
    return ref(page, "textbox", "Email"), ref(page, "textbox", "Password")


def args(login: Login, user: str | None, password: str, **more: str) -> SignInParams:
    return SignInParams(login=login.id, username_ref=user, password_ref=password, **more)


async def refused(tool: Tool[SignInParams, PageView], given: SignInParams, match: str) -> None:
    assert tool.prepare is not None
    with pytest.raises(BrowserToolError, match=match):
        await tool.prepare(given)


async def test_prepare_refuses_a_locked_vault_and_an_unknown_login(
    browsers: Browsers, shop: Running, logins: LoginVault
) -> None:
    user, password = await on_login_page(browsers, shop)
    login = logins.add(shop.url, USERNAME, PASSWORD)
    tool = sign_in_tool(browsers, logins)
    assert tool.prepare is not None
    assert (await tool.prepare(args(login, user, password))).args.site == shop.url  # the control
    await refused(tool, args(Login("nope", shop.url, USERNAME), user, password), "no saved login")
    google = logins.add(shop.url, USERNAME, "", "google")
    await refused(tool, args(google, user, password), "signs in with Google")
    logins.lock()
    await refused(tool, args(login, user, password), "locked")


async def test_prepare_refuses_any_other_origin(
    browsers: Browsers, shop: Running, logins: LoginVault
) -> None:
    user, password = await on_login_page(browsers, shop)
    port = shop.port
    tool = sign_in_tool(browsers, logins)
    for other in (
        f"http://localhost:{port + 1}",  # another port
        f"https://localhost:{port}",  # https for http
        f"http://127.0.0.1:{port}",  # another host
        f"http://sub.localhost:{port}",  # a subdomain
        "http://localhost",  # the default port
    ):
        login = logins.add(other, USERNAME, PASSWORD)
        await refused(tool, args(login, user, password), "only used on its own site")


async def test_a_login_saved_for_the_parent_site_is_not_used_on_a_subdomain(
    browsers: Browsers, shop: Running, logins: LoginVault
) -> None:
    conversation = uuid.uuid4()
    conversation_var.set(str(conversation))
    session = await browsers.start(conversation, "sign in", [shop.url], f"{shop.url}/login")
    await session.goto(f"http://app.localhost:{shop.port}/login")  # a subdomain of the site
    page = (await session.view()).page
    user, password = ref(page, "textbox", "Email"), ref(page, "textbox", "Password")
    login = logins.add(shop.url, USERNAME, PASSWORD)
    await refused(
        sign_in_tool(browsers, logins), args(login, user, password), "only used on its own site"
    )


async def test_prepare_refuses_a_password_ref_that_is_not_a_password_field(
    browsers: Browsers, shop: Running, logins: LoginVault
) -> None:
    user, password = await on_login_page(browsers, shop)
    login = logins.add(shop.url, USERNAME, PASSWORD)
    tool = sign_in_tool(browsers, logins)
    await refused(tool, args(login, user, user), "not a password field")  # the email box
    page = (await browsers.get(uuid.UUID(str(conversation_var.get()))).view()).page
    button = ref(page, "button", "Sign in")
    await refused(tool, args(login, user, button), "not a password field")
    await refused(tool, args(login, button, password), "not a field that takes text")
    assert tool.prepare is not None
    assert await tool.prepare(args(login, None, password))  # a form with the name already filled


async def test_prepare_requires_a_masked_password_field(
    browsers: Browsers, shop: Running, logins: LoginVault
) -> None:
    user, password = await on_login_page(browsers, shop)
    session = browsers.get(uuid.UUID(str(conversation_var.get())))
    field = session.page.locator("input[name=pw]")
    login = logins.add(shop.url, USERNAME, PASSWORD)
    tool = sign_in_tool(browsers, logins)
    assert tool.prepare is not None
    await field.evaluate("field => field.setAttribute('type', 'Password')")
    prepared = (await tool.prepare(args(login, user, password))).args
    await tool.handler(prepared)
    assert await session.page.input_value("input[name=pw]") == PASSWORD
    await field.evaluate("field => field.setAttribute('type', ' password ')")
    await refused(tool, args(login, user, password), "with its value hidden")
    await field.evaluate(
        "field => { field.type = 'text'; field.autocomplete = 'current-password'; }"
    )
    await refused(tool, args(login, user, password), "with its value hidden")


async def test_the_tool_never_takes_or_names_a_password(
    browsers: Browsers, logins: LoginVault
) -> None:
    tool = sign_in_tool(browsers, logins)
    spec = tool.spec().parameters
    assert set(spec["properties"]) == {"login", "password_ref", "username_ref"}
    assert spec["additionalProperties"] is False
    assert tool.requires_approval
    assert tool.always_asks == "it signs in with a saved password"
    assert tool.session is None
    assert "browser_sign_in" not in {t.name for t in browser_tools(browsers)}  # no vault, no tool


async def test_browser_logins_lists_only_this_pages_logins(
    browsers: Browsers, shop: Running, logins: LoginVault
) -> None:
    await on_login_page(browsers, shop)
    mine = logins.add(shop.url, USERNAME, PASSWORD)
    logins.add(f"http://127.0.0.1:{shop.port}", "other", PASSWORD)
    logins.add("https://bank.example", "ada", PASSWORD)
    (tool,) = [t for t in browser_tools(browsers, None, logins) if t.name == "browser_logins"]
    out = await tool.handler(tool.params())
    assert out.model_dump() == {
        "logins": [{"id": mine.id, "site": shop.url, "username": USERNAME, "method": "password"}]
    }
    assert PASSWORD not in out.model_dump_json()


async def test_the_card_names_site_and_username_asks_every_time_and_fills_both_fields_only(
    browsers: Browsers,
    shop: Running,
    logins: LoginVault,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    conversation_var.set(str(uuid.uuid4()))
    login = logins.add(shop.url, USERNAME, PASSWORD)
    registry = ToolRegistry(browser_tools(browsers, None, logins))
    brain = PageBrain(
        [
            calls(
                call(
                    "browser_start",
                    "s1",
                    task="sign in to the shop",
                    sites=[shop.url],
                    url=f"{shop.url}/login",
                )
            ),
            lambda page: calls(call("browser_logins", "l1")),
            lambda page: calls(call("browser_read", "r0")),
            lambda page: calls(
                call(
                    "browser_sign_in",
                    "g1",
                    login=login.id,
                    username_ref=ref(page, "textbox", "Email"),
                    password_ref=ref(page, "textbox", "Password"),
                )
            ),
            lambda page: calls(call("browser_read", "r1")),
            Message.assistant("The form is filled in; it is waiting for you to sign in."),
        ]
    )
    _, started = await run(brain, registry)
    (task,) = started.pending
    decided = {task.id: True}
    events, asked = await run(brain, registry, list(started.messages), decisions=decided)
    assert asked.stop == "approval_pending"
    (card,) = asked.pending
    assert card.tool == "browser_sign_in"
    site = shop.url
    assert card.summary == f"Sign in to {site} as {USERNAME}"
    assert card.session is None  # "Approve for this session" is never offered
    assert card.always == "it signs in with a saved password"
    assert PASSWORD not in json.dumps(card.arguments) + str(card.summary) + str(card.detail)
    assert PASSWORD not in repr(card)

    session = browsers.get(uuid.UUID(str(conversation_var.get())))
    assert await session.page.input_value("input[name=pw]") == ""  # nothing filled before the yes
    decided[card.id] = True
    events, done = await run(brain, registry, list(asked.messages), decisions=decided)
    assert done.stop == "final_answer", done.text
    assert not [e for e in events if isinstance(e, ApprovalNeeded)]
    # Both fields hold the login; Enter was not pressed, so nothing was submitted.
    assert await session.page.input_value("input[name=email]") == USERNAME
    assert await session.page.input_value("input[name=pw]") == PASSWORD
    assert shop.record.sign_ins == []
    assert session.page.url == f"{shop.url}/login"
    # What the brain read back after the fill hides the password field's value.
    views = [r.content for r in results(done.messages)]
    assert any("[password field]: filled (hidden)" in v for v in views)
    # The password is nowhere the brain, the saved chat or the logs could hold it.
    everything = repr(done.messages) + repr(events) + repr(brain.calls)
    assert PASSWORD not in everything
    for record in caplog.records:
        assert PASSWORD not in record.getMessage() + str(record.args)
        assert PASSPHRASE not in record.getMessage() + str(record.args)
    view = await session.view()
    assert PASSWORD not in view.page


async def test_a_page_that_changed_after_the_card_is_not_filled(
    browsers: Browsers, shop: Running, logins: LoginVault
) -> None:
    user, password = await on_login_page(browsers, shop)
    login = logins.add(shop.url, USERNAME, PASSWORD)
    tool = sign_in_tool(browsers, logins)
    assert tool.prepare is not None
    prepared = (await tool.prepare(args(login, user, password))).args
    session = browsers.get(uuid.UUID(str(conversation_var.get())))
    await session.page.evaluate("document.querySelector('input[name=pw]').name = 'other'")
    with pytest.raises(BrowserToolError, match="changed since"):
        await tool.handler(prepared)
    assert await session.page.input_value("input[name=email]") == ""


async def test_the_password_field_is_checked_again_after_the_username_is_filled(
    browsers: Browsers, shop: Running, logins: LoginVault
) -> None:
    user, password = await on_login_page(browsers, shop)
    login = logins.add(shop.url, USERNAME, PASSWORD)
    tool = sign_in_tool(browsers, logins)
    assert tool.prepare is not None
    prepared = (await tool.prepare(args(login, user, password))).args
    session = browsers.get(uuid.UUID(str(conversation_var.get())))
    await session.page.locator("input[name=email]").evaluate(
        """field => field.addEventListener('input', () => {
            document.querySelector('input[name=pw]').type = 'text';
        }, { once: true })"""
    )
    with pytest.raises(BrowserToolError, match="changed since"):
        await tool.handler(prepared)
    assert await session.page.input_value("input[name=pw]") == ""


async def test_a_locked_vault_or_a_moved_page_at_run_time_fills_nothing(
    browsers: Browsers, shop: Running, logins: LoginVault
) -> None:
    user, password = await on_login_page(browsers, shop)
    login = logins.add(shop.url, USERNAME, PASSWORD)
    tool = sign_in_tool(browsers, logins)
    assert tool.prepare is not None
    prepared = (await tool.prepare(args(login, user, password))).args
    logins.lock()
    with pytest.raises(BrowserToolError, match="locked"):
        await tool.handler(prepared)
    session = browsers.get(uuid.UUID(str(conversation_var.get())))
    assert await session.page.input_value("input[name=pw]") == ""
