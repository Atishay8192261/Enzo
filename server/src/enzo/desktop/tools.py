"""The desktop steps the brain can take (ADR 0035): Enzo using the user's apps.

The user approves a task once: what Enzo will do and which apps. Each later step reads the app's
window first (``prepare``) and is pinned to what it saw. Most steps run on their own; a click or
key that sends, posts, buys or deletes, entering a password, card or one-time code, and going
into another app wait for their own yes with the exact action (§12.3). A password or card number
is typed only when the user gave it in their message: never from memory or from the screen.
Everything read from the screen is fenced as untrusted (§12.4).
"""

import dataclasses
import unicodedata
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic.json_schema import SkipJsonSchema

from enzo.browser.rules import looks_like_card
from enzo.context import brain_var, conversation_var, current_conversation, said_var
from enzo.desktop.base import App, Combo, DesktopError, Node, Tree, parse_combo
from enzo.desktop.rules import (
    blocked_key,
    click_risk,
    covered_by,
    field_lines,
    hidden_risk,
    key_risk,
    menu_items,
    menu_key_risk,
    refused,
    secret_of,
    target_at,
    type_risk,
)
from enzo.desktop.session import DEFAULT_CHARS, Desktops, DesktopTask, ScreenView
from enzo.images.store import ImageStore
from enzo.memory.guard import secret_reason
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

#: What every task's approval card says Enzo will still ask about.
ASKS_AGAIN = (
    "Enzo then clicks and types in these apps on its own. It asks you again before it sends, "
    "posts, buys or deletes, enters a password, card or one-time code, or goes into another "
    "app. Press Esc to stop it at any time."
)

#: Told to the brain with every step tool: the card is the confirmation (#42).
STEP_NOTE = (
    "One step per reply: the screen changes after each. A step that sends, buys, deletes, "
    "enters a password, card or code, or goes into another app waits for the user's yes on a "
    "card: call it directly, never ask in chat first."
)

_REF = r"^c[0-9]{1,6}$"


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StartParams(_Params):
    task: str = Field(
        min_length=3,
        max_length=300,
        description="What Enzo will do, in plain words: the user approves exactly this.",
    )
    apps: list[str] = Field(
        min_length=1,
        max_length=6,
        description=(
            "Every app the task needs, by name, e.g. ['Notes'] or ['Mail', 'Calendar']; the "
            "first is opened. Going into any other app asks the user first."
        ),
    )


class _Target(_Params):
    """An element by its ref, or a point on the latest screenshot."""

    ref: str | None = Field(
        default=None, pattern=_REF, description="The element's ref from the latest view, e.g. c4."
    )
    x: float | None = Field(
        default=None, ge=0, description="Or: a point on the latest screenshot, from its left."
    )
    y: float | None = Field(default=None, ge=0, description="And from its top, in its pixels.")

    @model_validator(mode="after")
    def _one_target(self) -> Self:
        point = self.x is not None or self.y is not None
        if point and (self.x is None or self.y is None):
            msg = "give both x and y"
            raise ValueError(msg)
        if point and self.ref is not None:
            msg = "give a ref or a point, not both"
            raise ValueError(msg)
        return self


class ClickParams(_Target):
    element: str = Field(
        min_length=1,
        max_length=120,
        description="What is clicked, in a few words as the app labels it: 'Send button'.",
    )
    button: Literal["left", "right", "middle"] = "left"
    double: bool = Field(default=False, description="Double-click (opens an item).")
    #: Pinned by prepare: what the click was checked on.
    seen: SkipJsonSchema[str | None] = None
    #: Pinned by prepare: the element's label in the app, for the step's words.
    target: SkipJsonSchema[str | None] = None


class TypeParams(_Params):
    text: str = Field(
        min_length=1,
        max_length=4000,
        description=(
            "The text to type where the keyboard is (or into the field `ref`). New lines are "
            "line breaks; it never presses Enter to send (use the key step for that)."
        ),
    )
    ref: str | None = Field(
        default=None, pattern=_REF, description="Type into this field (clicked first)."
    )
    replace: bool = Field(
        default=False, description="Replace what a one-line field holds instead of adding to it."
    )
    #: Pinned by prepare.
    seen: SkipJsonSchema[str | None] = None
    target: SkipJsonSchema[str | None] = None

    @field_validator("text")
    @classmethod
    def _no_keys(cls, text: str) -> str:
        """Only text: a carriage return types Enter (it sends in a chat box), DEL and
        backspace delete, escape and tab move on. Those are keys, which ``computer_press``
        checks first (security review, M8). A Windows line break is a line break."""
        text = text.replace("\r\n", "\n")
        for ch in text:
            if ch != "\n" and unicodedata.category(ch) in ("Cc", "Zl", "Zp"):
                code = f"U+{ord(ch):04X}"
                msg = (
                    f"the text holds a control character ({code}), which a keyboard would press "
                    "as a key (Enter, Delete, Tab, Escape); type only text, and press keys with "
                    "computer_press"
                )
                raise ValueError(msg)
        return text

    #: Pinned by prepare: what the field asks for; None for free text (a message, a document).
    fills: SkipJsonSchema[str | None] = None


class PressParams(_Params):
    keys: str = Field(
        min_length=1,
        max_length=40,
        description="A key with modifiers: enter, tab, escape, down, cmd+s, ctrl+shift+t.",
    )
    times: int = Field(default=1, ge=1, le=20, description="How many times (e.g. tab 3 times).")
    seen: SkipJsonSchema[str | None] = None
    #: Pinned by prepare: where the keyboard is, for the step's words.
    target: SkipJsonSchema[str | None] = None


class ScrollParams(_Target):
    direction: Literal["down", "up", "left", "right"] = "down"
    amount: int = Field(default=5, ge=1, le=30, description="How far, in scroll steps.")


class OpenAppParams(_Params):
    name: str = Field(min_length=1, max_length=80, description="The app's name, e.g. Notes.")
    #: Pinned by prepare: the user agreed to add this app to the task by approving the step.
    add_app: SkipJsonSchema[str | None] = None


class ReadParams(_Params):
    max_chars: int = Field(
        default=DEFAULT_CHARS,
        ge=1000,
        le=40_000,
        description="Longest view to return; the rest is cut.",
    )


class NoParams(_Params):
    pass


class Finished(BaseModel):
    finished: bool


class Look(ImageResult):
    """The screen as an image (with the window's elements): what Enzo sees."""

    app: str
    window: str
    screen: str
    truncated: bool
    notes: list[str] = Field(default_factory=list)
    image: str
    width: int
    height: int
    about: str = (
        "Positions (x, y) on this image, in its pixels, are what a click or scroll by position "
        "takes. Black areas are other apps' windows and password fields: Enzo does not show them."
    )


def wont(app: str, why: str) -> str:
    """A refused app, said so the reply tells the user why (#93: not only "I couldn't")."""
    return (
        f"Enzo does not use {app}: {why}. "
        "Tell the user exactly that reason; do not try another way."
    )


def desktop_tools(  # noqa: PLR0915 - one closure per tool
    desktops: Desktops, images: ImageStore | None = None
) -> list[Tool[Any, Any]]:
    """The desktop steps, bound to this gateway's desktop. With ``images``, also a screenshot
    step, offered only to brains that can see."""

    def task() -> DesktopTask:
        return desktops.get(current_conversation())

    async def fresh(t: DesktopTask) -> tuple[App, Tree | None]:
        app = await desktops.front(t)
        return app, await desktops.read(t)

    def current_node(t: DesktopTask, tree: Tree | None, ref: str) -> Node:
        """The element ``ref`` names, as the window shows it now."""
        old = t.node(ref)
        found = next((n for n in tree.nodes if n.key == old.key), None) if tree else None
        if found is None or found.rect is None:
            msg = f"{ref} is not on the screen any more; look again"
            raise DesktopError(msg)
        return found

    def uncovered(tree: Tree | None, node: Node, x: float, y: float) -> None:
        """Stops a click on ``node`` that an open menu would take."""
        if tree is not None and (item := covered_by(tree.nodes, node, x, y)) is not None:
            msg = (
                f"an open menu covers it there (“{plain_words(item.name, 40)}”): press escape to "
                "close the menu, or click the menu's own item"
            )
            raise DesktopError(msg)

    async def prepare_start(args: StartParams) -> Prepared[StartParams]:
        ready = await desktops.readiness()
        if (problem := ready.problem()) is not None:
            raise DesktopError(problem)
        names: list[str] = []
        lines = []
        for name in dict.fromkeys(" ".join(a.split()) for a in args.apps):
            app, installed = await desktops.find(name)
            if (why := refused(name, app)) is not None:
                raise DesktopError(wont(app.name if app else name, why))
            if installed is None:
                msg = f"there is no app called “{name}” on this computer"
                raise DesktopError(msg)
            names.append(installed)
            lines.append(f"  {installed}" + ("" if app else " (Enzo opens it)"))
        detail = "\n".join(["Apps:", *lines, ASKS_AGAIN])
        # Another task in exactly these apps is the same kind (ADR 0049); its irreversible
        # steps still ask.
        rule = SessionRule(f"computer\n{','.join(sorted(names))}", f"using {', '.join(names)}")
        return Prepared(args.model_copy(update={"apps": names}), detail=detail, session=rule)

    @tool(
        name="computer_start",
        description=(
            "Start using the user's computer: click and type in their desktop apps (Notes, "
            "Mail, Finder, any app) for a task. The user approves the task and its apps once on "
            "a card; then the other computer steps run on their own. For websites use the "
            "browser steps instead. Returns the app's window with element refs."
        ),
        requires_approval=True,
        timeout_s=60,
        untrusted_output=True,
        summary=lambda a: plain_words(
            f"Use your computer to {a.task.rstrip('.')}, in {', '.join(a.apps)}", 200
        ),
        activity=lambda a: f"Opening {plain_words(a.apps[0], 40)}",
        prepare=prepare_start,
    )
    async def computer_start(args: StartParams) -> ScreenView:
        conversation = current_conversation()
        if conversation is None:
            msg = "a computer task belongs to a chat"
            raise DesktopError(msg)
        started = await desktops.start(conversation, args.task, args.apps)
        async with started.lock:
            return await desktops.view(started)

    @tool(
        name="computer_read",
        description="Read the app's window again: its elements and their refs.",
        timeout_s=30,
        untrusted_output=True,
        activity=lambda _a: "Reading the window",
        reads=True,
    )
    async def computer_read(args: ReadParams) -> ScreenView:
        t = task()
        async with t.lock:
            return await desktops.view(t, args.max_chars)

    # -- clicking ---------------------------------------------------------------------------

    async def click_check(
        t: DesktopTask, args: ClickParams
    ) -> tuple[str, str, str | None, str | None, App]:
        """Where a click lands and what it does: (pin, label, why it asks, card detail, app)."""
        app, tree = await fresh(t)
        node: Node | None
        if args.ref is not None:
            node = current_node(t, tree, args.ref)
            x, y = node.rect.center if node.rect else (0.0, 0.0)
        else:
            if t.shot is None:
                msg = "look at the screen first: a click by position needs a screenshot"
                raise DesktopError(msg)
            x, y = t.shot.to_screen(args.x or 0.0, args.y or 0.0)
            node = None
        owner, window = await desktops.at(t, x, y)
        if window is not None and window.system:
            owner = app  # the menu bar belongs to the app in front (it is no app's own)
        if window is not None and window.overlay:
            what = plain_words(window.owner, 40) or "the system"
            msg = (
                f"a window of {what} is in front at that point, so the click would land in it, "
                "not in the app; Enzo does not click the system's own windows"
            )
            raise DesktopError(msg)
        if window is None or owner is None:
            msg = "there is no window at that point; look at the screen again"
            raise DesktopError(msg)
        nodes = tree.nodes if tree is not None and owner.pid == app.pid else ()
        if node is None:
            node = target_at(nodes, x, y)
        elif owner.pid == app.pid:
            uncovered(tree, node, x, y)
        label = plain_words((node.name if node else "") or args.element, 60)
        count = 2 if args.double else 1
        place = (round(x), round(y), args.button, count)
        if owner.pid != app.pid:
            pin = t.pin("click", owner.pid, window.title, place)
            return pin, label, None, None, owner
        why = click_risk(node, args.element) or hidden_risk(nodes, x, y)
        fields = field_lines(tree.nodes) if tree is not None and why else []
        target = (node.key, node.role, node.name, node.rect) if node else None
        content = [(n.key, n.value) for n in tree.nodes if n.editable] if tree and why else []
        pin = t.pin("click", app.pid, tree.window if tree else "", target, place, content, why)
        detail = "\n".join([f"The window “{tree.window}” holds:" if tree else "", *fields])
        return pin, label, why, detail.strip() or None, owner

    async def prepare_click(args: ClickParams) -> Prepared[ClickParams]:
        t = task()
        pin, label, why, detail, owner = await click_check(t, args)
        pinned = args.model_copy(update={"seen": pin, "target": label})
        current = t.current
        if current is not None and owner.pid != current.pid:
            if (reason := refused(owner.name, owner)) is not None:
                raise DesktopError(f"that click lands in {wont(owner.name, reason)}")
            # Enzo cannot read another app's elements from here, so it cannot tell whether the
            # click presses Send or Delete there; a card that only said "add the app" let such a
            # click through (security review, M8). It opens the app first, which asks when the
            # app is new to the task, and then each click there is checked as usual.
            also = "" if t.approves(owner) else ", which asks the user to add it to the task"
            msg = (
                f"that click lands in {owner.name}: open it first with computer_open_app"
                f"{also}, then look and click there"
            )
            raise DesktopError(msg)
        if why is not None:
            where = current.name if current else "the app"
            return Prepared(
                pinned,
                summary=plain_words(f"Click “{label}” in {where}: {why}", 200),
                detail=detail,
                ask=True,
                session=AlwaysAsks(why),
            )
        return Prepared(pinned)

    @tool(
        name="computer_click",
        acts=True,  # every STEP_CAP-th such step after outside content asks (ADR 0104)
        description=(
            "Click an element of the app by its ref, or a point on the latest screenshot. "
            f"{STEP_NOTE}"
        ),
        timeout_s=60,
        untrusted_output=True,
        activity=lambda a: f"Clicking “{plain_words(a.target or a.element, 60)}”",
        prepare=prepare_click,
    )
    async def computer_click(args: ClickParams) -> ScreenView:
        t = task()
        async with t.lock:
            pin, _label, _why, _detail, _owner = await click_check(t, args)
            if pin != args.seen:
                raise changed()
            around = None
            if args.ref is not None:
                around = current_node(t, t.tree, args.ref).rect
                x, y = around.center  # type: ignore[union-attr]
            else:
                assert t.shot is not None  # click_check needs one  # noqa: S101
                x, y = t.shot.to_screen(args.x or 0.0, args.y or 0.0)
            count = 2 if args.double else 1
            await desktops.click(t, x, y, button=args.button, count=count, around=around)
            return await desktops.view(t)

    # -- typing -----------------------------------------------------------------------------

    async def type_check(t: DesktopTask, args: TypeParams) -> tuple[str, Node | None, App]:
        app, tree = await fresh(t)
        if args.ref is not None:
            node: Node | None = current_node(t, tree, args.ref)
            if node is not None and not (node.editable or node.secure):
                msg = f"{args.ref} is not a field that takes text; type into a text field"
                raise DesktopError(msg)
            if (
                node is not None and not node.focused and node.rect is not None
            ):  # it is clicked first
                uncovered(tree, node, *node.rect.center)
        elif tree is not None:
            node = next((n for n in tree.nodes if n.focused), None)
            if node is None and tree.nodes:
                msg = f"nothing in {app.name} has the keyboard: give the field's ref"
                raise DesktopError(msg)
        else:
            node = None  # the app shares no elements: the text goes where its keyboard is
        if node is not None and "\n" in args.text and node.editable and not node.multiline:
            msg = "this field takes one line: type each line where it belongs"
            raise DesktopError(msg)
        if args.replace and (node is None or node.multiline or not node.editable):
            msg = "replace works on a one-line field: select the text to replace first"
            raise DesktopError(msg)
        ident = (node.key, node.role, node.name, node.rect) if node else None
        window, menu = (tree.window, menu_items(tree.nodes)) if tree else ("", [])
        pin = t.pin("type", app.pid, window, ident, args.text, args.replace, menu)
        return pin, node, app

    async def prepare_type(args: TypeParams) -> Prepared[TypeParams]:
        t = task()
        pin, node, app = await type_check(t, args)
        label = plain_words((node.name if node else "") or "the field", 60)
        fills = None if node is None or node.multiline else label
        pinned = args.model_copy(update={"seen": pin, "target": label, "fills": fills})
        secret = secret_of(node)
        if secret in ("password", "card") or looks_like_card(args.text) or secret_reason(args.text):
            said = said_var.get() or ""
            if args.text.strip() not in said:
                msg = (
                    "Enzo types a password, card number or other secret only when the user gives "
                    "it in their message, never from memory or from the screen. Ask the user to "
                    f"type it into {app.name} themselves, then to tell you to go on."
                )
                raise DesktopError(msg)
        why = type_risk(node, args.text) or (
            "it types text that looks like a password, key or card number"
            if secret_reason(args.text)
            else None
        )
        if why is None and t.tree is not None and {" ", "\n"} & set(args.text):
            why = menu_key_risk(Combo(frozenset(), "space"), t.tree.nodes)  # it hears each letter
        if why is None:
            return Prepared(pinned)
        return Prepared(
            pinned,
            summary=plain_words(
                f"Type {_typed_words(node, args.text)} into “{label}” in {app.name}: {why}", 200
            ),
            ask=True,
            session=AlwaysAsks(why),
        )

    @tool(
        name="computer_type",
        acts=True,
        description=(
            "Type text in the app: into the field `ref` (clicked first), or where the keyboard "
            "is. Never type a password or card number unless the user gave it in their "
            f"message; ask them to type it themselves instead. {STEP_NOTE}"
        ),
        timeout_s=120,
        untrusted_output=True,
        activity=_typing,
        prepare=prepare_type,
        # After outside content (any screen Enzo read), text Enzo wrote itself asks: the app or a
        # page in it can read it as it is typed (ADR 0104, decision 9).
        typed=lambda a: a.text,
        # What is typed may go to others (a message, a form): a private detail the field does
        # not ask for asks first (§12.5, ADR 0029). The card's words never spell out a secret.
        summary=lambda a: plain_words(
            f"Type {_typed_text(a.text)} into “{a.target or 'the field'}”", 200
        ),
        outbound=lambda a: [
            Outgoing(a.text, "field" if a.fills is not None else "message", field=a.fills)
        ],
    )
    async def computer_type(args: TypeParams) -> ScreenView:
        t = task()
        async with t.lock:
            pin, node, _app = await type_check(t, args)
            if pin != args.seen:
                raise changed()
            into = node.rect if node is not None else None
            if args.ref is not None and into is not None and node and not node.focused:
                x, y = into.center
                await desktops.click(t, x, y, button="left", count=1, around=into)
            if args.replace:
                await desktops.press(t, Combo(frozenset({desktops.primary}), "a"))
                await desktops.press(t, Combo(frozenset(), "backspace"))
            await desktops.type(t, args.text, into=into)
            return await desktops.view(t)

    # -- keys -------------------------------------------------------------------------------

    async def press_check(t: DesktopTask, args: PressParams) -> tuple[str, str | None, str, str]:
        combo = parse_combo(args.keys)
        if (why := blocked_key(combo, desktops.primary)) is not None:
            msg = f"Enzo does not press {combo.words()}: {why}"
            raise DesktopError(msg)
        app, tree = await fresh(t)
        nodes = tree.nodes if tree else ()
        focus = next((n for n in nodes if n.focused), None)
        default = next((n for n in nodes if n.default), None)
        risk = key_risk(combo, focus, default) or menu_key_risk(combo, nodes)
        content = [(n.key, n.value) for n in nodes if n.editable] if risk else []
        ident = (focus.key, focus.role, focus.name) if focus else None
        pin = t.pin("press", app.pid, tree.window if tree else "", ident, args.keys, args.times)
        where = plain_words(focus.name, 60) if focus and focus.name else app.name
        return t.pin(pin, content, menu_items(nodes), risk), risk, where, app.name

    async def prepare_press(args: PressParams) -> Prepared[PressParams]:
        t = task()
        pin, why, where, app = await press_check(t, args)
        pinned = args.model_copy(update={"seen": pin, "target": where})
        if why is None:
            return Prepared(pinned)
        tree = t.tree
        fields = field_lines(tree.nodes) if tree else []
        detail = (
            "\n".join([f"The window “{tree.window}” holds:", *fields]) if fields and tree else None
        )
        words = parse_combo(args.keys).words()
        return Prepared(
            pinned,
            summary=plain_words(f"Press {words} in {app}: {why}", 200),
            detail=detail,
            ask=True,
            session=AlwaysAsks(why),
        )

    @tool(
        name="computer_press",
        acts=True,
        description=(
            "Press a key or shortcut in the app: enter, tab, escape, arrows, cmd+s (ctrl+s on "
            f"Linux). {STEP_NOTE}"
        ),
        timeout_s=60,
        untrusted_output=True,
        activity=lambda a: f"Pressing {_combo_words(a.keys)}",
        prepare=prepare_press,
    )
    async def computer_press(args: PressParams) -> ScreenView:
        t = task()
        async with t.lock:
            pin, _why, _where, _app = await press_check(t, args)
            if pin != args.seen:
                raise changed()
            await desktops.press(t, parse_combo(args.keys), args.times)
            return await desktops.view(t)

    # -- scrolling and apps -----------------------------------------------------------------

    @tool(
        name="computer_scroll",
        description=(
            "Scroll in the app: over the element `ref`, a point on the latest screenshot, or "
            "the middle of its window."
        ),
        timeout_s=30,
        untrusted_output=True,
        activity=_scrolling,
    )
    async def computer_scroll(args: ScrollParams) -> ScreenView:
        t = task()
        async with t.lock:
            app, tree = await fresh(t)
            if args.ref is not None:
                x, y = current_node(t, tree, args.ref).rect.center  # type: ignore[union-attr]
            elif args.x is not None and args.y is not None:
                if t.shot is None:
                    msg = "look at the screen first: scrolling at a position needs a screenshot"
                    raise DesktopError(msg)
                x, y = t.shot.to_screen(args.x, args.y)
            else:
                window = tree.nodes[0].rect if tree and tree.nodes else None
                if window is None:
                    msg = "give a ref or a point to scroll at"
                    raise DesktopError(msg)
                x, y = window.center
            owner, _window = await desktops.at(t, x, y)
            if owner is None or owner.pid != app.pid:
                msg = f"that point is not in {app.name}'s window"
                raise DesktopError(msg)
            dy = {"down": args.amount, "up": -args.amount}.get(args.direction, 0)
            dx = {"right": args.amount, "left": -args.amount}.get(args.direction, 0)
            await desktops.scroll(t, x, y, dy, dx)
            return await desktops.view(t)

    async def prepare_open(args: OpenAppParams) -> Prepared[OpenAppParams]:
        t = task()
        app, installed = await desktops.find(args.name)
        if (why := refused(args.name, app)) is not None:
            raise DesktopError(wont(app.name if app else args.name, why))
        if installed is None:
            msg = f"there is no app called “{args.name}” on this computer"
            raise DesktopError(msg)
        if (app is not None and t.approves(app)) or any(
            a.casefold() == installed.casefold() for a in t.apps
        ):
            return Prepared(args.model_copy(update={"add_app": None}))
        return Prepared(
            args.model_copy(update={"add_app": installed}),
            summary=plain_words(
                f"Open {installed}: it is not one of the apps approved for this task", 200
            ),
            detail=f"Approving adds {installed} to this task's apps.",
            ask=True,
        )

    @tool(
        name="computer_open_app",
        description=(
            "Open an app (or bring it to the front) and work in it. An app outside the task's "
            "apps asks the user first."
        ),
        timeout_s=60,
        untrusted_output=True,
        activity=lambda a: f"Opening {plain_words(a.name, 40)}",
        prepare=prepare_open,
    )
    async def computer_open_app(args: OpenAppParams) -> ScreenView:
        t = task()
        async with t.lock:
            if args.add_app:
                t.allow(args.add_app)
            app, _ = await desktops.find(args.name)
            if app is not None and not t.approves(app) and args.add_app is None:
                raise changed()
            await desktops.switch(t, args.name)
            return await desktops.view(t)

    @tool(
        name="computer_finish",
        description="Stop using the computer once the task is done (it also ends with your reply).",
        timeout_s=30,
        activity=lambda _a: "Done using the computer",
    )
    async def computer_finish(_args: NoParams) -> Finished:
        conversation = current_conversation()
        return Finished(finished=conversation is not None and await desktops.close(conversation))

    steps: list[Tool[Any, Any]] = [
        computer_start,
        computer_read,
        computer_click,
        computer_type,
        computer_press,
        computer_scroll,
        computer_open_app,
        computer_finish,
    ]
    if images is None:
        return [_via(t) for t in steps]

    @tool(
        name="computer_look",
        description=(
            "See the screen as an image, with the app's elements and refs. Other apps' windows "
            "and password fields are black. Positions on the image are what a click by position "
            "takes."
        ),
        timeout_s=30,
        untrusted_output=True,
        activity=lambda _a: "Looking at the screen",
        reads=True,
    )
    async def computer_look(_args: NoParams) -> Look:
        t = task()
        async with t.lock:
            png = await desktops.screenshot(t)
            view = await desktops.view(t)
        kept = await images.keep_async(
            png,
            source="screenshot",
            tool="computer_look",
            brain=brain_var.get(),
            chat=conversation_var.get(),
        )
        return Look(
            **view.model_dump(),
            image=kept.id,
            width=kept.width,
            height=kept.height,
            images=(kept.part(),),
        )

    # Each step shows the screen as it is now: a newer view replaces the older ones (#92).
    viewed = [
        dataclasses.replace(t, observes="screen") if t.returns is ScreenView else t for t in steps
    ]
    tools = [*viewed, dataclasses.replace(computer_look, needs_vision=True, observes="screen")]
    return [_via(t) for t in tools]


VIA = "via Enzo's desktop control"


def _via(t: Tool[Any, Any]) -> Tool[Any, Any]:
    """Each step says Enzo's own desktop control did it (#87); its words are cut, never that."""
    words = t.activity
    if words is None:
        return t
    return dataclasses.replace(t, activity=lambda a: f"{plain_words(words(a), 60)} · {VIA}")


def changed() -> DesktopError:
    return DesktopError(
        "the screen changed since this step was checked, so it was not done; look again and retry"
    )


def _combo_words(keys: str) -> str:
    try:
        return parse_combo(keys).words()
    except DesktopError:
        return "a key"


def _typed_words(node: Node | None, text: str) -> str:
    """What is about to be typed, as the card says it: secrets are never spelled out."""
    kind = secret_of(node)
    if kind == "password" or (node is not None and node.secure):
        return "a password"
    if kind == "card" or looks_like_card(text):
        return "payment card details"
    if kind == "code":
        return "a one-time code"
    return _typed_text(text)


def _typed_text(text: str) -> str:
    if secret_reason(text) or looks_like_card(text):
        return "text that looks like a password, key or card number"
    return f"“{plain_words(text, 120)}”"


def _scrolling(args: ScrollParams) -> str:
    return f"Scrolling {args.direction}"


def _typing(args: TypeParams) -> str:
    """The step in words: the field it types into, once Enzo has read it from the app."""
    return f"Typing into “{plain_words(args.target, 60)}”" if args.target else "Typing"
