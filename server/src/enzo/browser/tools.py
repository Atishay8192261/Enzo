"""The browser steps the brain can take (spec §7.2.4 live browser task, ADR 0027).

The user approves a task once: what Enzo will do and the exact sites. Every later step checks the
live page first (``prepare``) and is pinned to what it saw; most run on their own, and the ones
that buy, send, delete, enter a password, card or one-time code, or leave the sites wait for their
own yes with the exact action (§12.3). Everything read from a page is fenced as untrusted (§12.4).
"""

import dataclasses
from collections.abc import Callable
from typing import Any, Literal
from urllib.parse import quote, quote_plus, urlsplit

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Locator
from pydantic import BaseModel, ConfigDict, Field
from pydantic.json_schema import SkipJsonSchema

from enzo.browser.control import ASK_TOOL as ASK_CONTROL
from enzo.browser.held import ASK_TOOL, HeldSignIns, held_key
from enzo.browser.rules import (
    ELEMENT_JS,
    Element,
    click_risk,
    form_lines,
    looks_like_card,
    masked,
    secret_kind,
    type_risk,
)
from enzo.browser.session import (
    DEFAULT_CHARS,
    Browsers,
    BrowserToolError,
    PageView,
    Session,
    site_or_error,
)
from enzo.browser.sites import allowed, split_site
from enzo.context import brain_var, conversation_var, current_conversation
from enzo.images.store import ImageStore
from enzo.logins import Login, LoginsError, LoginVault, no_password, origin_of
from enzo.memory.guard import secret_reason
from enzo.tools.boundaries import FACE_REFUSAL, is_face_search_site
from enzo.tools.registry import (
    AlwaysAsks,
    ImageResult,
    Outgoing,
    Prepared,
    SessionRule,
    Tool,
    plain_words,
    tool,
)
from enzo.tools.web import address_words, page_name, private_addresses

#: What every task's approval card says Enzo will still ask about.
ASKS_AGAIN = (
    "Enzo then clicks and types on its own. It asks you again before it buys or pays, sends or "
    "posts, deletes, enters a password, card or one-time code, or goes to another site. "
    "Esc stops it."
)

#: Told to the brain with every step tool: the card is the confirmation (#42).
STEP_NOTE = (
    "One step per reply: the page changes after each. A step that buys, sends, deletes, enters "
    "a password, card or code, or leaves the task's sites waits for the user's yes on a card: "
    "call it directly, never ask in chat first."
)

_REF = r"^[A-Za-z0-9]{1,16}$"


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StartParams(_Params):
    task: str = Field(
        min_length=3,
        max_length=300,
        description="What Enzo will do, in plain words: the user approves exactly this.",
    )
    sites: list[str] = Field(
        min_length=1,
        max_length=8,
        description=(
            "Every site the task needs, e.g. ['amazon.com', 'bestbuy.com']. A site covers its "
            "subdomains. Going anywhere else asks the user first."
        ),
    )
    url: str = Field(
        min_length=1, max_length=2000, description="The first page to open, on one of the sites."
    )


class OpenParams(_Params):
    url: str = Field(min_length=1, max_length=2000, description="The http(s) address to open.")
    #: Pinned by prepare: a site the user agreed to add to the task by approving this call.
    add_site: SkipJsonSchema[str | None] = None


class _RefParams(_Params):
    ref: str = Field(pattern=_REF, description="The element's ref from the latest page, e.g. e12.")
    element: str = Field(
        min_length=1,
        max_length=120,
        description="The element in a few words, as the page labels it: 'Add to cart button'.",
    )
    #: Pinned by prepare: the element (and, for a step that asks, the form) it was checked on.
    seen: SkipJsonSchema[str | None] = None
    #: Pinned by prepare: the element's label on the page, for the step's words.
    target: SkipJsonSchema[str | None] = None


class ClickParams(_RefParams):
    #: Pinned by prepare: the approved site a link leads to, outside the task's sites.
    leave_to: SkipJsonSchema[str | None] = None


class TypeParams(_RefParams):
    text: str = Field(max_length=4000, description="The text to type; it replaces what is there.")
    submit: bool = Field(default=False, description="Press Enter afterwards (submits the form).")
    #: Pinned by prepare: what the field asks for (label, name, autocomplete hint); None for
    #: an editor that takes free text, like a message box (ADR 0029).
    fills: SkipJsonSchema[str | None] = None


class SelectParams(_RefParams):
    option: str = Field(min_length=1, max_length=300, description="The option's label or value.")


class ScrollParams(_Params):
    direction: Literal["down", "up"] = Field(default="down", description="Which way to scroll.")


class ReadParams(_Params):
    max_chars: int = Field(
        default=DEFAULT_CHARS,
        ge=1000,
        le=40_000,
        description="Longest page text to return; the rest is cut.",
    )


class NoParams(_Params):
    pass


class SignInParams(_Params):
    login: str = Field(
        min_length=1, max_length=64, description="The login's id, from browser_logins."
    )
    password_ref: str = Field(pattern=_REF, description="The ref of the page's password field.")
    username_ref: str | None = Field(
        default=None,
        pattern=_REF,
        description="The ref of the page's username or email field; leave out if it is filled.",
    )
    #: Pinned by prepare: the password field, and the username field, as they were checked.
    seen: SkipJsonSchema[str | None] = None
    seen_user: SkipJsonSchema[str | None] = None
    #: Pinned by prepare: whom it signs in as and where, for the card's words.
    site: SkipJsonSchema[str | None] = None
    username: SkipJsonSchema[str | None] = None


class AskSignInParams(_Params):
    password_ref: str = Field(pattern=_REF, description="The ref of the page's password field.")
    username_ref: str | None = Field(
        default=None,
        pattern=_REF,
        description="The ref of the page's username or email field; leave out if it is filled.",
    )
    username_hint: str | None = Field(
        default=None,
        max_length=200,
        description="The username or email the user is likely to use here, if you know it.",
    )
    #: Pinned by prepare: the two fields as they were checked, and the page's site.
    seen: SkipJsonSchema[str | None] = None
    seen_user: SkipJsonSchema[str | None] = None
    site: SkipJsonSchema[str | None] = None


class AskControlParams(_Params):
    reason: str = Field(
        min_length=1,
        max_length=200,
        description=(
            "What the user needs to do on the page themselves, in a few plain words: "
            "'solve the check that asks if you are a person', 'sign in with your phone'."
        ),
    )


class SavedLogin(BaseModel):
    id: str
    site: str
    username: str
    #: "password" (browser_sign_in fills it), or "google", "microsoft", "email_code": the user
    #: signs in with the site's own button or a code, never a filled password.
    method: str = "password"


class SavedLogins(BaseModel):
    logins: list[SavedLogin]


class Closed(BaseModel):
    closed: bool


class Screenshot(ImageResult):
    """What the page looks like: the image comes with the result (ADR 0033)."""

    site: str
    url: str
    title: str
    image: str
    width: int
    height: int


def browser_tools(  # noqa: PLR0915 - one closure per tool
    browsers: Browsers,
    images: ImageStore | None = None,
    logins: LoginVault | None = None,
    held: HeldSignIns | None = None,
    *,
    control: bool = True,
) -> list[Tool[Any, Any]]:
    """The browser steps, bound to this gateway's browser. With ``images``, also a screenshot
    step, offered only to brains that can see (ADR 0027 left it out until images existed). With
    ``logins``, also the steps that sign in from the user's login vault (ADR 0093). With
    ``held``, also the step that asks the user to sign in once on a card (one-time sign-in). With
    ``control``, also the step that asks the user to take control for one step (ADR 0111)."""

    def session() -> Session:
        return browsers.get(current_conversation())

    async def prepare_start(args: StartParams) -> Prepared[StartParams]:
        sites = list(dict.fromkeys(site_or_error(s) for s in args.sites))
        _no_face_search(*sites, args.url)
        if urlsplit(args.url).scheme not in ("http", "https") or not allowed(args.url, sites):
            msg = "the first page must be an http(s) address on one of the task's sites"
            raise BrowserToolError(msg)
        lines, local = [], []
        for site in sites:
            local.append(await _local(site))
            if local[-1] and split_site(site)[1] == browsers.own_port:
                msg = f"{site} is Enzo itself; a browser task never opens Enzo's own gateway"
                raise BrowserToolError(msg)
            lines.append(
                f"  {site}" + (" (on this computer or your local network)" if local[-1] else "")
            )
        detail = "\n".join(
            ["Sites (and their subdomains):", *lines, f"First page: {args.url}", ASKS_AGAIN]
        )
        # Another task on exactly these sites is the same kind (ADR 0049); its risky steps
        # (buying, sending, a password, leaving the sites) still ask.
        session = (
            None
            if any(local)
            else SessionRule(
                f"browser\n{','.join(sorted(sites))}", f"browser tasks on {', '.join(sites)}"
            )
        )
        return Prepared(args.model_copy(update={"sites": sites}), detail=detail, session=session)

    @tool(
        name="browser_start",
        description=(
            "Start a browser task: use a real web browser for the user, for pages that need "
            "clicks, forms, a cart or a login (read_page is enough to just read a page). The "
            "user approves the task and its sites once on a card; then the other browser steps "
            "run on their own. Returns the first page with element refs."
        ),
        requires_approval=True,
        timeout_s=90,
        untrusted_output=True,
        summary=lambda a: plain_words(
            f"Use your browser to {a.task.rstrip('.')}, on {', '.join(a.sites)}", 200
        ),
        activity=lambda a: f"Opening {page_name(a.url)}",
        prepare=prepare_start,
        address=_sites_named,
        outbound=lambda a: [Outgoing(address_words(a.url), "address")],
    )
    async def browser_start(args: StartParams) -> PageView:
        conversation = current_conversation()
        if conversation is None:
            msg = "a browser task belongs to a chat"
            raise BrowserToolError(msg)
        started = await browsers.start(conversation, args.task, args.sites, args.url)
        async with started.lock:
            return await started.view()

    async def prepare_open(args: OpenParams) -> Prepared[OpenParams]:
        s = session()
        if urlsplit(args.url).scheme not in ("http", "https"):
            msg = "only http and https addresses can be opened"
            raise BrowserToolError(msg)
        _no_face_search(args.url)
        site = site_or_error(args.url)
        if allowed(args.url, s.sites):
            return Prepared(args.model_copy(update={"add_site": None}))
        local = await _local(site)
        return Prepared(
            args.model_copy(update={"add_site": site}),
            summary=plain_words(
                f"Open {site} in the browser: it is not one of the sites approved for this task",
                200,
            ),
            detail=(
                f"Address: {args.url}\n"
                + ("It is on this computer or your local network.\n" if local else "")
                + "Approving adds it to this task's sites."
            ),
            ask=True,
            session=None if local else _site_rule(site),
        )

    @tool(
        name="browser_open",
        acts=True,  # every STEP_CAP-th such step after outside content asks (ADR 0104)
        description=(
            "Open an address in the running browser task. A site outside the task's sites asks "
            "the user first, and so does an address not written on a page or by the user: to "
            "search a site, type into its search box."
        ),
        timeout_s=60,
        untrusted_output=True,
        activity=lambda a: f"Opening {page_name(a.url)}",
        prepare=prepare_open,
        # After outside content, an address Enzo wrote itself asks, even on an approved site: a
        # page could have it carry what Enzo knows there in coded form (ADR 0104, decision 9).
        address=_own_address,
        # An address that carries a private detail asks first (§12.5, ADR 0029).
        summary=lambda a: plain_words(f"Open {a.url} in the browser", 200),
        outbound=lambda a: [Outgoing(address_words(a.url), "address")],
    )
    async def browser_open(args: OpenParams) -> PageView:
        s = session()
        async with s.lock:
            if args.add_site:
                s.allow(args.add_site)
            await s.goto(args.url)
            return await s.view()

    async def prepare_click(args: ClickParams) -> Prepared[ClickParams]:
        s = session()
        element = await s.inspect(args.ref)
        label = _label(element, args.element)
        leave = _leaves(element, s)
        pinned = args.model_copy(
            update={"seen": s.click_pin(element), "target": label, "leave_to": leave}
        )
        why = click_risk(element)
        if leave is not None:
            # A risky click asks every time, even on a site approved for the session.
            risky = f"; {why}" if why else ""
            return Prepared(
                pinned,
                summary=plain_words(
                    f"Click “{label}” on {s.site}: it goes to {leave}, which is not one of the "
                    f"sites approved for this task{risky}",
                    200,
                ),
                detail=f"Link: {element.href}\nApproving adds {leave} to this task's sites.",
                ask=True,
                session=AlwaysAsks(why)
                if why
                else None
                if await _local(leave)
                else _site_rule(leave),
            )
        if why:
            detail = _form_detail(element) if element.submits and element.form_fields else None
            return Prepared(
                pinned,
                summary=plain_words(f"Click “{label}” on {s.site}: {why}", 200),
                detail=detail,
                ask=True,
                session=AlwaysAsks(why),
            )
        return Prepared(pinned)

    @tool(
        name="browser_click",
        acts=True,
        description=f"Click an element of the page by its ref. {STEP_NOTE}",
        timeout_s=60,
        untrusted_output=True,
        activity=lambda a: f"Clicking “{plain_words(a.target or a.element, 60)}”",
        prepare=prepare_click,
    )
    async def browser_click(args: ClickParams) -> PageView:
        s = session()
        async with s.lock:
            await s.check_pin(args.ref, args.seen, s.click_pin)
            if args.leave_to:
                s.allow(args.leave_to)
            locator = s.page.locator(f"aria-ref={args.ref}")
            await s.act(locator.click, f"could not click “{args.target or args.element}”")
            return await s.view()

    async def prepare_type(args: TypeParams) -> Prepared[TypeParams]:
        s = session()
        element = await s.inspect(args.ref)
        if element.field is None and not element.editable:
            msg = f"{args.ref} is not a field that takes text; type into a text field"
            raise BrowserToolError(msg)
        label = _label(element, args.element)
        pinned = args.model_copy(
            update={
                "seen": s.type_pin(element, args.text, submit=args.submit),
                "target": label,
                "fills": _fills(element),
            }
        )
        why = type_risk(element, args.text, submit=args.submit)
        if why is None:
            return Prepared(pinned)
        what = _typed_words(element, args.text)
        enter = " and press Enter" if args.submit else ""
        detail = None
        if args.submit and element.form_fields:
            typed = element.model_copy(
                update={
                    "form_fields": tuple(
                        f.model_copy(update={"value": args.text}) if f == element.field else f
                        for f in element.form_fields
                    )
                }
            )
            detail = _form_detail(typed)
        return Prepared(
            pinned,
            summary=plain_words(f"Type {what} into “{label}” on {s.site}{enter}: {why}", 200),
            detail=detail,
            ask=True,
            session=AlwaysAsks(why),
        )

    @tool(
        name="browser_type",
        acts=True,
        description=(
            "Type into a field of the page by its ref (replacing what is there); submit presses "
            "Enter. Give a site only what it needs for the task. Never ask the user for a "
            f"password in chat: they can sign in themselves in the browser window. {STEP_NOTE}"
        ),
        timeout_s=60,
        untrusted_output=True,
        activity=lambda a: (
            f"Typing into “{plain_words(a.target or a.element, 60)}”"
            + (" and pressing Enter" if a.submit else "")
        ),
        prepare=prepare_type,
        # After outside content, text Enzo wrote itself asks: the page reads it as it is typed,
        # even unsubmitted (ADR 0104, decision 9).
        typed=lambda a: a.text,
        # What is typed goes to the site: a private detail the field does not ask for asks
        # first (§12.5, ADR 0029). The card's words never spell out a secret.
        summary=lambda a: plain_words(
            f"Type {_typed_text(a.text)} into “{a.target or a.element}”"
            + (" and press Enter" if a.submit else ""),
            200,
        ),
        outbound=lambda a: [
            Outgoing(a.text, "field" if a.fills is not None else "message", field=a.fills)
        ],
    )
    async def browser_type(args: TypeParams) -> PageView:
        s = session()
        async with s.lock:
            await s.check_pin(
                args.ref, args.seen, lambda e: s.type_pin(e, args.text, submit=args.submit)
            )
            locator = s.page.locator(f"aria-ref={args.ref}")
            what = f"could not type into “{args.target or args.element}”"
            await s.act(lambda: locator.fill(args.text), what)
            if args.submit:
                await s.act(lambda: locator.press("Enter"), what)
            return await s.view()

    async def prepare_select(args: SelectParams) -> Prepared[SelectParams]:
        s = session()
        element = await s.inspect(args.ref)
        if element.field is None or element.field.tag != "select":
            msg = f"{args.ref} is not a list of options; click it instead"
            raise BrowserToolError(msg)
        label = _label(element, args.element)
        return Prepared(
            args.model_copy(update={"seen": s.pin(element, form=False), "target": label})
        )

    @tool(
        name="browser_select",
        acts=True,
        description=f"Choose an option in a drop-down list of the page by its ref. {STEP_NOTE}",
        timeout_s=60,
        untrusted_output=True,
        activity=lambda a: (
            f"Choosing “{plain_words(a.option, 40)}” in “{plain_words(a.target or a.element, 40)}”"
        ),
        prepare=prepare_select,
    )
    async def browser_select(args: SelectParams) -> PageView:
        s = session()
        async with s.lock:
            await s.check_pin(args.ref, args.seen, lambda e: s.pin(e, form=False))
            locator = s.page.locator(f"aria-ref={args.ref}")
            what = f"could not choose “{args.option}”"

            async def choose() -> None:
                try:
                    await locator.select_option(label=args.option)
                except Exception:
                    await locator.select_option(value=args.option)

            await s.act(choose, what)
            return await s.view()

    @tool(
        name="browser_scroll",
        description="Scroll the page, so it loads more of itself.",
        timeout_s=30,
        untrusted_output=True,
        activity=_scrolling,
    )
    async def browser_scroll(args: ScrollParams) -> PageView:
        s = session()
        async with s.lock:
            dy = 800 if args.direction == "down" else -800
            await s.act(lambda: s.page.mouse.wheel(0, dy), "could not scroll")
            return await s.view()

    @tool(
        name="browser_back",
        description="Go back to the previous page of the browser task.",
        timeout_s=60,
        untrusted_output=True,
        activity=lambda _a: "Going back a page",
    )
    async def browser_back(_args: NoParams) -> PageView:
        s = session()
        async with s.lock:

            async def back() -> None:
                await s.page.go_back()

            await s.act(back, "could not go back")
            return await s.view()

    @tool(
        name="browser_read",
        description="Read the browser task's current page again, e.g. more of a long page.",
        timeout_s=30,
        untrusted_output=True,
        activity=lambda _a: "Reading the page",
        reads=True,
    )
    async def browser_read(args: ReadParams) -> PageView:
        s = session()
        async with s.lock:
            return await s.view(args.max_chars)

    @tool(
        name="browser_close",
        description="End the browser task once it is done (it also ends with your reply).",
        timeout_s=30,
        activity=lambda _a: "Closing the browser",
    )
    async def browser_close(_args: NoParams) -> Closed:
        conversation = current_conversation()
        closed = conversation is not None and await browsers.close(conversation)
        return Closed(closed=closed)

    steps: list[Tool[Any, Any]] = [
        browser_start,
        browser_open,
        browser_click,
        browser_type,
        browser_select,
        browser_scroll,
        browser_back,
        browser_read,
        browser_close,
    ]
    if logins is not None:
        steps += _sign_in_steps(session, logins)
    if held is not None:
        steps.append(_ask_sign_in_step(session, held))
    if control:
        steps.append(_ask_control_step(session))
    if images is None:
        return steps

    @tool(
        name="browser_screenshot",
        description=(
            "See the browser task's current page as an image (what is on screen), when the "
            "layout, a picture or a chart matters. Password, card and code fields are blacked "
            "out. Use browser_read for the page's text and element refs."
        ),
        timeout_s=30,
        untrusted_output=True,
        activity=lambda _a: "Looking at the page",
        reads=True,
    )
    async def browser_screenshot(_args: NoParams) -> Screenshot:
        s = session()
        async with s.lock:
            png = await s.screenshot()
            url, title = s.page.url, await s.page.title()
        kept = await images.keep_async(
            png,
            source="screenshot",
            tool="browser_screenshot",
            brain=brain_var.get(),
            chat=conversation_var.get(),
        )
        return Screenshot(
            site=s.site,
            url=url,
            title=title,
            image=kept.id,
            width=kept.width,
            height=kept.height,
            images=(kept.part(),),
        )

    # Each step shows the page as it is now: a newer view replaces the older ones (#92).
    viewed = [
        dataclasses.replace(t, observes="browser") if t.returns is PageView else t for t in steps
    ]
    return [*viewed, dataclasses.replace(browser_screenshot, needs_vision=True, observes="browser")]


_MASKED_INPUT = "(field) => field instanceof HTMLInputElement && field.type === 'password'"


def _sign_in_steps(session: Callable[[], Session], logins: LoginVault) -> list[Tool[Any, Any]]:
    """Sign-in steps: the brain names a saved login and two fields; code types the password."""

    def refused(exc: LoginsError) -> BrowserToolError:
        return BrowserToolError(str(exc))

    def on_site(s: Session, login: Login) -> None:
        # The origin must be the same: a subdomain, another port or http for https is another site.
        if origin_of(s.page.url) != login.site:
            msg = f"this page is not {login.site}: a saved login is only used on its own site"
            raise BrowserToolError(msg)

    async def prepare_sign_in(args: SignInParams) -> Prepared[SignInParams]:
        s = session()
        if not logins.unlocked:
            msg = "the login vault is locked: ask the user to unlock it in Enzo's settings first"
            raise BrowserToolError(msg)
        login = next((x for x in logins.logins() if x.id == args.login), None)
        if login is None:
            msg = "there is no saved login with that id: list them with browser_logins"
            raise BrowserToolError(msg)
        if login.method != "password":
            raise refused(no_password(login))
        password = await s.inspect(args.password_ref)  # refuses a page outside the task's sites
        on_site(s, login)
        masked = await s.page.locator(f"aria-ref={args.password_ref}").evaluate(_MASKED_INPUT)
        if password.field is None or not masked:
            msg = f"{args.password_ref} is not a password field with its value hidden"
            raise BrowserToolError(msg)
        seen_user = None
        if args.username_ref is not None:
            user = await s.inspect(args.username_ref)
            if user.field is None and not user.editable:
                msg = f"{args.username_ref} is not a field that takes text"
                raise BrowserToolError(msg)
            seen_user = s.pin(user, form=False)
        pinned = args.model_copy(
            update={
                "seen": s.pin(password, form=False),
                "seen_user": seen_user,
                "site": login.site,
                "username": login.username,
            }
        )
        return Prepared(
            pinned,
            summary=plain_words(f"Sign in to {login.site} as {login.username}", 200),
            detail="Enzo fills in the saved password. It does not press Enter or click sign in.",
        )

    @tool(
        name="browser_logins",
        description=(
            "List the user's saved logins for the site the browser is on now (id, site, "
            "username, method; never a password). Use browser_sign_in to fill in a login whose "
            "method is password. For google, microsoft or email_code, use the site's own "
            "button for that way in instead."
        ),
        timeout_s=30,
        untrusted_output=True,  # a site and a username are the user's words, fenced like a page
        activity=lambda _a: "Looking for saved logins",
        reads=True,
    )
    async def browser_logins(_args: NoParams) -> SavedLogins:
        found = logins.for_site(origin_of(session().page.url))
        return SavedLogins(
            logins=[
                SavedLogin(id=x.id, site=x.site, username=x.username, method=x.method)
                for x in found
            ]
        )

    @tool(
        name="browser_sign_in",
        description=(
            "Fill in the sign-in form of the current page with one of the user's saved logins: "
            "the username and password go into the two fields by their refs. It never presses "
            "Enter: click the form's sign-in button next. You never see the password. The user "
            "approves each use on a card. Needs the vault unlocked and the page on the login's "
            "own site."
        ),
        requires_approval=True,
        always_asks="it signs in with a saved password",
        timeout_s=60,
        untrusted_output=True,
        summary=lambda a: plain_words(f"Sign in to {a.site} as {a.username}", 200),
        activity=lambda a: f"Signing in to {a.site or 'the page'}",
        prepare=prepare_sign_in,
    )
    async def browser_sign_in(args: SignInParams) -> PageView:
        s = session()
        async with s.lock:
            await s.check_pin(args.password_ref, args.seen, lambda e: s.pin(e, form=False))
            if args.username_ref is not None:
                await s.check_pin(args.username_ref, args.seen_user, lambda e: s.pin(e, form=False))
            try:
                login, password = logins.reveal(args.login)
            except LoginsError as exc:
                raise refused(exc) from exc
            on_site(s, login)
            if args.username_ref is not None:
                user = s.page.locator(f"aria-ref={args.username_ref}")
                await _fill(s, user, login.username, "could not fill in the username", password)
            on_site(s, login)
            await _fill_saved_password(s, logins, args, login, password)
            view = await s.view()
            return view.model_copy(
                update={
                    "page": _hide_password(view.page, password),
                    "title": _hide_password(view.title, password),
                    "url": _hide_password(view.url, password),
                    "notes": [_hide_password(note, password) for note in view.notes],
                }
            )

    return [browser_logins, browser_sign_in]


def _ask_control_step(session: Callable[[], Session]) -> Tool[Any, Any]:
    """Ask the user, on a card, to take control of the browser for a step only they can do
    (ADR 0111, question 4). The card grants nothing: the user starts control themselves, and the
    step runs once they answer, with the page as it is after they hand back."""

    async def prepare(args: AskControlParams) -> Prepared[AskControlParams]:
        s = session()
        s.require_open()
        reason = plain_words(args.reason, 200)
        # The site is read from the page, not the brain: the card says where control would be.
        where = s.site if s.on_allowed_page() else "this page"
        return Prepared(
            args.model_copy(update={"reason": reason}),
            summary=plain_words(f"Take control of the browser on {where}: {reason}", 260),
            detail=(
                "Press Take control on the browser view, do the step yourself, then hand back. "
                "Enzo sees only when you had control, not what you saw or typed. Answer this "
                "card after you hand back."
            ),
        )

    @tool(
        name=ASK_CONTROL,
        description=(
            "Ask the user to take control of the browser for a step only they can do: a check "
            "that asks if they are a person, a sign-in on their phone, a code sent to them. The "
            "user takes control and hands it back; you then get the page as it is. Never use it "
            "for a password: see browser_ask_sign_in."
        ),
        requires_approval=True,
        always_asks="the user does this step themselves",
        timeout_s=60,
        untrusted_output=True,
        summary=lambda a: plain_words(f"Take control of the browser: {a.reason}", 260),
        activity=lambda _a: "Waiting for you to hand the browser back",
        prepare=prepare,
    )
    async def browser_ask_control(_args: AskControlParams) -> PageView:
        s = session()  # refused while the user still has control
        async with s.lock:
            view = await s.view()
        if not any(note.startswith("The user had control") for note in view.notes):
            view.notes.append(
                "The user answered the card but did not take control since the last look at the "
                "page. Look at the page: the step may be done, or ask them again."
            )
        return view

    return browser_ask_control


def _ask_sign_in_step(session: Callable[[], Session], held: HeldSignIns) -> Tool[Any, Any]:
    """Sign in once with details the user types on the card: no saved login is needed, and the
    details are never kept, shown to the brain or put in the chat (gap 2)."""

    async def prepare(args: AskSignInParams) -> Prepared[AskSignInParams]:
        s = session()
        password = await s.inspect(args.password_ref)  # refuses a page outside the task's sites
        site = origin_of(s.page.url)
        if site is None:
            msg = "this page is not an http or https site, so Enzo does not sign in on it"
            raise BrowserToolError(msg)
        masked = await s.page.locator(f"aria-ref={args.password_ref}").evaluate(_MASKED_INPUT)
        if password.field is None or not masked:
            msg = f"{args.password_ref} is not a password field with its value hidden"
            raise BrowserToolError(msg)
        seen_user = None
        if args.username_ref is not None:
            user = await s.inspect(args.username_ref)
            if user.field is None and not user.editable:
                msg = f"{args.username_ref} is not a field that takes text"
                raise BrowserToolError(msg)
            seen_user = s.pin(user, form=False)
        hint = plain_words(args.username_hint, 200) if args.username_hint else None
        pinned = args.model_copy(
            update={
                "seen": s.pin(password, form=False),
                "seen_user": seen_user,
                "site": site,
                "username_hint": hint,
            }
        )
        return Prepared(
            pinned,
            summary=plain_words(f"Sign in to {site} with details you type once", 200),
            detail=(
                "You type the username and password on this card. Enzo fills them into this "
                "page once and keeps neither. It does not press Enter or click sign in."
            ),
        )

    @tool(
        name=ASK_TOOL,
        description=(
            "When no saved login fits (see browser_logins), ask the user to type a username and "
            "password for the current page on a card. Enzo fills the two fields by their refs "
            "once and keeps neither; you never see them. It never presses Enter: click the "
            "form's sign-in button next. Needs a hidden password field on the page."
        ),
        requires_approval=True,
        always_asks="the user types a password for it",
        timeout_s=60,
        untrusted_output=True,
        summary=lambda a: plain_words(f"Sign in to {a.site} with details you type once", 200),
        activity=lambda a: f"Signing in to {a.site or 'the page'}",
        prepare=prepare,
    )
    async def browser_ask_sign_in(args: AskSignInParams) -> PageView:
        s = session()
        chat = current_conversation()
        key = held_key(str(chat), args.model_dump()) if chat is not None else None
        typed = held.take(key) if key is not None else None
        if typed is None:
            msg = (
                "the sign-in details were not received or were not kept (they last two "
                "minutes and a restart drops them): ask the user again"
            )
            raise BrowserToolError(msg)
        username, password = typed
        async with s.lock:
            await s.check_pin(args.password_ref, args.seen, lambda e: s.pin(e, form=False))
            if args.username_ref is not None:
                await s.check_pin(args.username_ref, args.seen_user, lambda e: s.pin(e, form=False))
            if origin_of(s.page.url) != args.site:
                msg = f"this page is no longer {args.site}, so the details were not filled"
                raise BrowserToolError(msg)
            if args.username_ref is not None and username:
                user = s.page.locator(f"aria-ref={args.username_ref}")
                await _fill(s, user, username, "could not fill in the username", password)
            await _fill_typed_password(s, args, password)
            view = await s.view()
            return view.model_copy(
                update={
                    "page": _hide_typed(view.page, username, password),
                    "title": _hide_typed(view.title, username, password),
                    "url": _hide_typed(view.url, username, password),
                    "notes": [_hide_typed(note, username, password) for note in view.notes],
                }
            )

    return browser_ask_sign_in


async def _fill_typed_password(s: Session, args: AskSignInParams, password: str) -> None:
    """Fill the approved password field, checked again on the element itself just before."""
    try:
        locator = s.page.locator(f"aria-ref={args.password_ref}")
        handle = await locator.element_handle(timeout=5000)
        try:
            target = Element.model_validate(await handle.evaluate(ELEMENT_JS))
            if (
                target.field is None
                or not await handle.evaluate(_MASKED_INPUT)
                or origin_of(target.page_url) != args.site
                or s.pin(target, form=False) != args.seen
            ):
                msg = "the password field changed since it was approved, so it was not filled"
                raise BrowserToolError(msg)
            try:
                await s.act(
                    lambda: handle.fill(password, timeout=5000), "could not fill in the password"
                )
            except BrowserToolError:
                msg = "the password could not be filled safely; check the page and try again"
                raise BrowserToolError(msg) from None
        finally:
            await handle.dispose()
    except PlaywrightError:
        msg = "the approved password field is no longer available, so it was not filled"
        raise BrowserToolError(msg) from None


def _hide_typed(value: str, username: str, password: str) -> str:
    """The page with what the user typed on the card taken out: the brain never sees either.
    A username shorter than four characters is left, since it would blank out ordinary words."""
    value = _hide_password(value, password)
    if len(username) >= 4:
        value = value.replace(username, "(username)")
    return value


async def _fill_saved_password(
    s: Session, logins: LoginVault, args: SignInParams, login: Login, password: str
) -> None:
    try:
        locator = s.page.locator(f"aria-ref={args.password_ref}")
        handle = await locator.element_handle(timeout=5000)
        try:
            target = Element.model_validate(await handle.evaluate(ELEMENT_JS))
            if (
                target.field is None
                or not await handle.evaluate(_MASKED_INPUT)
                or origin_of(target.page_url) != login.site
                or s.pin(target, form=False) != args.seen
            ):
                msg = "the password field changed since it was approved, so it was not filled"
                raise BrowserToolError(msg)
            try:
                current_login, current_password = logins.reveal(login.id)
            except LoginsError as exc:
                raise BrowserToolError(str(exc)) from exc
            if current_login != login or current_password != password:
                msg = "the saved login changed after approval, so it was not filled"
                raise BrowserToolError(msg)
            # The handle cannot retarget a field in a replacement document.
            try:
                await s.act(
                    lambda: handle.fill(current_password, timeout=5000),
                    "could not fill in the password",
                )
            except BrowserToolError:
                msg = "the saved password could not be filled safely; check the page and try again"
                raise BrowserToolError(msg) from None
        finally:
            await handle.dispose()
    except PlaywrightError:
        msg = "the approved password field is no longer available, so it was not filled"
        raise BrowserToolError(msg) from None


def _hide_password(value: str, password: str) -> str:
    if not password:
        return value
    forms = {password, quote(password, safe=""), quote_plus(password)}
    for form in sorted(forms, key=len, reverse=True):
        value = value.replace(form, "(password)")
    return value


async def _fill(s: Session, locator: Locator, text: str, what: str, password: str) -> None:
    """Fill a field; a failure never repeats the password back."""
    try:
        await s.act(lambda: locator.fill(text), what)
    except BrowserToolError as exc:
        raise BrowserToolError(str(exc).replace(password, "(password)")) from exc


def _scrolling(args: ScrollParams) -> str:
    return f"Scrolling {args.direction}"


def _label(element: Element, said: str) -> str:
    """The element as the page labels it; the brain's words when the page gives none."""
    return plain_words(element.label or said, 60)


def _leaves(element: Element, s: Session) -> str | None:
    """The site a link goes to, when it is outside the task's sites."""
    href = element.href
    if not href or urlsplit(href).scheme not in ("http", "https") or allowed(href, s.sites):
        return None
    _no_face_search(href)
    return site_or_error(href)


def _no_face_search(*addresses: str) -> None:
    """A hard boundary (ADR 0105): no approval opens or adds a face search engine."""
    if any(is_face_search_site(a) for a in addresses):
        raise BrowserToolError(FACE_REFUSAL)


def _own_address(p: OpenParams) -> tuple[str, ...]:
    """The parts of an address the brain could have written itself: its path, query and fragment,
    as a page's links name them (often without the site), and its site. A task's site covers its
    subdomains, so the name in front of it can carry something too. A front page's path cannot."""
    parts = urlsplit(p.url)
    site = f"//{parts.netloc}"
    if parts.path in ("", "/") and not parts.query and not parts.fragment:
        return (site,)
    own = parts.path or "/"
    if parts.query:
        own += f"?{parts.query}"
    if parts.fragment:
        own += f"#{parts.fragment}"
    return (own, site)


def _sites_named(p: StartParams) -> tuple[str, ...]:
    """The sites a task's card names, known from then on. That card always asks."""
    return (
        *(f"//{s.split('://', 1)[-1].split('/', 1)[0]}" for s in p.sites),
        *_own_address(OpenParams(url=p.url)),
    )


def _typed_words(element: Element, text: str) -> str:
    """What is about to be typed, as the card says it: secrets are never spelled out."""
    kind = secret_kind(element.field) if element.field else None
    if kind == "password":
        return "a password"
    if kind == "card" or looks_like_card(text):
        shown = masked("card", text)
        return f"payment card details ({shown})" if "ending" in shown else "payment card details"
    if kind == "code":
        return "a one-time code"
    return f"“{plain_words(text, 80)}”"


def _typed_text(text: str) -> str:
    """Typed text as a card says it, when the field itself is not a secret one."""
    if secret_reason(text) or looks_like_card(text):
        return "text that looks like a password, key or card number"
    return f"“{plain_words(text, 120)}”"


def _fills(element: Element) -> str | None:
    """What a field asks for, in the page's words; None for a free-text editor."""
    f = element.field
    if f is None:
        return None
    words = (f.label, f.name, f.id, f.placeholder, f.autocomplete, f.type)
    return " ".join(w for w in words if w) or "field"


def _form_detail(element: Element) -> str:
    """What a form will send, field by field, for the approval card (§12.3, §12.5)."""
    to = element.form_action or element.page_url
    return "\n".join([f"This sends to {page_name(to)}:", *form_lines(element.form_fields)])


def _site_rule(site: str) -> SessionRule:
    """Going to this site from a browser task is one kind (ADR 0049)."""
    return SessionRule(f"browser-site\n{site}", f"opening pages on {site}")


async def _local(site: str) -> bool:
    """The site is on this computer or the user's local network."""
    host, port = split_site(site)
    return bool(await private_addresses(host, port or 80))
