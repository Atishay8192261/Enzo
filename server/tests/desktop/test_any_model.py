"""What let a model down in a laptop task was often Enzo (#86): a view with nothing in it, a step
that did nothing and did not say so, a menu it could not see, a job cut short. Each is the same
for every model, so it is checked here without one."""

import uuid
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from typing import Any

import pytest

from enzo.agent.loop import (
    DEFAULT_MAX_STEPS,
    SCREEN_STEPS,
    TurnDone,
    TurnOutcome,
    _step_limit,
    _Turn,
)
from enzo.agent.service import ConversationService
from enzo.brain import Message, ToolResult
from enzo.desktop.base import DesktopError, Node, Rect, parse_combo
from enzo.desktop.rules import click_risk, hidden_risk, menu_key_risk, target_at
from enzo.desktop.session import Desktops
from enzo.desktop.tools import desktop_tools
from enzo.desktop.walk import Element, walk
from enzo.store.repository import Store
from enzo.tools import ToolRegistry
from enzo.tools.registry import ToolOutcome
from tests.desktop.fakes import Element as Shown
from tests.desktop.fakes import FakeDesktop, postbox
from tests.desktop.helpers import (
    ScreenBrain,
    call,
    calls,
    drain,
    make_desktops,
    make_service,
    start,
)
from tests.desktop.test_service import approved, started_task

pytestmark = pytest.mark.usefixtures("store")


@pytest.fixture
def fake() -> FakeDesktop:
    return FakeDesktop(postbox())


@pytest.fixture
async def desktops(fake: FakeDesktop) -> AsyncIterator[Desktops]:
    d = make_desktops(fake)
    yield d
    await d.close_all()


# -- opening an app ---------------------------------------------------------------------------


async def test_the_first_view_of_an_app_that_opens_waits_for_its_window(desktops: Desktops) -> None:
    opening = postbox()
    opening.coming = 2
    fake = FakeDesktop(opening)
    desktops = make_desktops(fake)
    try:
        view = await desktops.view(desktops.get(await started_task(desktops)))
        assert '- button "Send"' in view.screen
    finally:
        await desktops.close_all()


async def test_an_app_running_with_every_window_closed_is_opened_again(
    fake: FakeDesktop, desktops: Desktops
) -> None:
    fake.front().coming = -1
    view = await desktops.view(desktops.get(await started_task(desktops)))
    assert fake.log.count("reopened Postbox") == 1
    assert '- button "Send"' in view.screen


async def test_an_app_that_shows_no_window_says_so(
    fake: FakeDesktop, desktops: Desktops, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("enzo.desktop.session.WINDOW_WAIT_S", 0.0)
    monkeypatch.setattr(fake, "launch", lambda _name: False)
    fake.front().coming = -1
    view = await desktops.view(desktops.get(await started_task(desktops)))
    assert view.screen == ""
    assert view.notes == [
        "Postbox shows no window. Open one from its menus or with a shortcut, such as ctrl+n."
    ]


# -- a step that did nothing ------------------------------------------------------------------


async def step(desktops: Desktops, name: str, **args: object) -> list[str]:
    tool = ToolRegistry(desktop_tools(desktops)).get(name)
    assert tool is not None
    params = tool.params.model_validate(args)
    if tool.prepare is not None:
        params = (await tool.prepare(params)).args
    notes: list[str] = (await tool.handler(params)).notes
    return notes


async def test_a_step_that_changed_nothing_says_so_and_one_that_did_does_not(
    desktops: Desktops,
) -> None:
    await started_task(desktops)
    same = "The window reads the same as before this step."
    pressed = await step(desktops, "computer_click", ref="c6", element="Save draft")
    assert any(n.startswith(same) for n in pressed)
    typed = await step(desktops, "computer_type", ref="c2", text="bob@example.com")
    assert not any(n.startswith(same) for n in typed)
    # Reading again is no step: it says nothing about one.
    assert await step(desktops, "computer_read") == []


# -- how long a job may take --------------------------------------------------------------------


async def through(
    store: Store, svc: ConversationService, chat: uuid.UUID, words: str
) -> TurnOutcome:
    """The whole job, with a yes to the task and to every 20th step after the screen was read."""
    events = await drain(await svc.send(chat, words))
    while (last := next(e.outcome for e in events if isinstance(e, TurnDone))).pending:
        events = await approved(store, svc, chat, events)
    return last


async def test_a_job_in_an_app_gets_the_steps_it_needs_one_at_a_time(
    store: Store, desktops: Desktops, fake: FakeDesktop
) -> None:
    """Enzo asks for one step per reply here, so 16 replies were 13 clicks and no more."""
    presses = [calls(call("computer_press", f"p{i}", keys="down")) for i in range(24)]
    brain = ScreenBrain([start(), *presses, Message.assistant("Done.")])
    svc = make_service(store, brain, desktops)
    chat = await store.create_conversation("main")
    last = await through(store, svc, chat, "go down 24 lines")
    assert (last.stop, last.text) == ("final_answer", "Done.")
    assert fake.log.count("key down") == 24


async def test_a_job_in_an_app_still_ends(store: Store, desktops: Desktops) -> None:
    reads = [calls(call("computer_read", f"r{i}")) for i in range(60)]
    svc = make_service(
        store,
        ScreenBrain([start(), calls(call("computer_press", "p", keys="down")), *reads]),
        desktops,
    )
    last = await through(store, svc, await store.create_conversation("main"), "read for ever")
    assert (last.stop, last.steps) == ("max_steps", SCREEN_STEPS)


def test_a_limit_set_for_the_turn_stays_whatever_its_number(desktops: Desktops) -> None:
    registry = ToolRegistry(desktop_tools(desktops))
    press = call("computer_press", "p", keys="down")
    result = ToolResult(call_id="p", name=press.name, content="")
    turn = _Turn([], tool_outcomes=[ToolOutcome(press, result, "ok", 0.0)])
    limits = [_step_limit(turn, registry, n) for n in (None, 4, DEFAULT_MAX_STEPS)]
    assert limits == [SCREEN_STEPS, 4, DEFAULT_MAX_STEPS]


# -- what a Mac's window list holds --------------------------------------------------------------


@dataclass
class Ax:
    """An element as the Mac's accessibility tree gives it."""

    role: str
    name: str = ""
    rect: Rect | None = None
    children: Sequence["Ax"] = ()
    scrolls: bool = False
    #: A menu, or an item of one: its own items show only while it is open.
    folded: bool = False
    asked: list[str] = field(default_factory=list)


def read(el: Ax, depth: int, path: str) -> Element[Ax]:
    el.asked.append(path)
    node = Node(el.role, el.name, rect=el.rect, depth=depth, key=f"{path or '/'}:{el.role}")
    return Element(node, el.children, scrolls=el.scrolls, folded=el.folded)


def rows(count: int) -> list[Ax]:
    """A list of notes as Notes.app gives it: every row, on screen or not."""
    out = []
    for i in range(count):
        at = Rect(0, 100 + 60 * i, 200, 60)
        out.append(Ax("row", "", at, [Ax("text", f"Note {i}", at)]))
    return out


def notes(count: int) -> Ax:
    listed = Ax("container", "", Rect(0, 100, 200, 500), rows(count), scrolls=True)
    body = Ax("text area", "", Rect(200, 100, 800, 9000))  # a long note: as tall as its text
    page = Ax("container", "", Rect(200, 100, 800, 500), [body], scrolls=True)
    return Ax("window", "Notes", Rect(0, 0, 1000, 600), [listed, page])


def test_a_long_list_never_hides_the_rest_of_the_window() -> None:
    found = walk([notes(2000)], read, limit=400)
    assert not found.cut
    assert found.more  # the list goes on past what is on screen
    assert [n.name for n in found.nodes if n.role == "text"] == [f"Note {i}" for i in range(9)]
    assert any(n.role == "text area" for n in found.nodes)


def test_an_element_partly_out_of_view_is_clicked_where_it_shows() -> None:
    found = walk([notes(20)], read, limit=400)
    area = next(n for n in found.nodes if n.role == "text area")
    assert area.rect == Rect(200, 100, 800, 500)
    half = next(n for n in found.nodes if n.name == "Note 8")  # 580 to 640, the list ends at 600
    assert half.rect == Rect(0, 580, 200, 20)


def test_only_an_open_menu_shows_its_items() -> None:
    def bar(folded: bool) -> Ax:
        item = Ax("menu item", "Make Upper Case", Rect(60, 50, 200, 20))
        menu = Ax("menu", "", Rect(60, 24, 200, 300), [item])
        return Ax("menu", "Edit", Rect(60, 0, 40, 24), [menu], folded=folded)

    closed, opened = bar(folded=True), bar(folded=False)
    assert [n.name for n in walk([closed], read, limit=400).nodes] == ["Edit"]
    assert closed.children[0].asked == []  # not even read: a menu bar holds hundreds of items
    assert "Make Upper Case" in [n.name for n in walk([opened], read, limit=400).nodes]


def test_a_click_on_an_open_menu_is_the_menus_not_the_buttons_beneath() -> None:
    button = Node("button", "Bold", rect=Rect(70, 50, 20, 20))
    item = Node("menu item", "Delete Note", rect=Rect(60, 50, 200, 20))
    assert target_at([button, item], 75, 60) is item


def test_a_submenu_is_in_front_of_the_menu_it_came_from() -> None:
    parent = Node("menu item", "Format", rect=Rect(60, 50, 200, 20))
    sub = Node("menu item", "Delete All Messages", rect=Rect(100, 50, 200, 20))
    assert target_at([parent, sub], 150, 60) is sub


#: Over "Save draft" (300,330) of the postbox.
OVER_DRAFT = Shown("menu item", "Delete Message", Rect(290, 320, 200, 40))
OVER_FIELD = Shown("menu item", "Delete Message", Rect(150, 160, 300, 30))


async def prepared(d: Desktops, name: str, **args: Any) -> tuple[Any, Any]:
    tool = ToolRegistry(desktop_tools(d)).get(name)
    assert tool is not None
    assert tool.prepare is not None
    return tool, await tool.prepare(tool.params.model_validate(args))


async def test_a_ref_an_open_menu_covers_is_not_clicked(
    fake: FakeDesktop, desktops: Desktops
) -> None:
    fake.front().elements.append(OVER_DRAFT)
    await started_task(desktops)
    with pytest.raises(DesktopError, match="an open menu covers it"):
        await prepared(desktops, "computer_click", ref="c6", element="Save draft")
    _, item = await prepared(desktops, "computer_click", ref="c7", element="Delete Message")
    assert item.ask  # the menu's own item is clicked as any other
    assert not any("pressed" in line for line in fake.log)


async def test_a_field_an_open_menu_covers_is_not_clicked_to_type(
    fake: FakeDesktop, desktops: Desktops
) -> None:
    fake.front().elements.append(OVER_FIELD)
    await started_task(desktops)
    with pytest.raises(DesktopError, match="an open menu covers it"):
        await prepared(desktops, "computer_type", ref="c2", text="hello")


async def test_a_menu_that_opens_after_the_check_stops_the_click(
    fake: FakeDesktop, desktops: Desktops
) -> None:
    await started_task(desktops)
    tool, ready = await prepared(desktops, "computer_click", ref="c6", element="Save draft")
    assert not ready.ask
    fake.front().elements.append(OVER_DRAFT)
    with pytest.raises(DesktopError):
        await tool.handler(ready.args)
    assert not any("pressed" in line for line in fake.log)


def test_a_risky_button_under_the_point_asks_whatever_is_on_top() -> None:
    send = Node("button", "Send", rect=Rect(10, 10, 60, 20))
    drawn = Node("menu item", "Next", rect=Rect(0, 0, 900, 900))
    assert hidden_risk([send, drawn], 30, 20) == "it sends or posts something"
    assert hidden_risk([send, drawn], 300, 200) is None


def test_enter_in_an_open_menu_asks_when_an_item_would() -> None:
    enter, space, down = (parse_combo(k) for k in ("enter", "space", "down"))
    risky = [Node("menu item", "Copy"), Node("menu item", "Delete Note")]
    assert menu_key_risk(enter, risky) == "it deletes or cancels something"
    assert menu_key_risk(space, risky) == "it deletes or cancels something"
    assert menu_key_risk(down, risky) is None
    assert menu_key_risk(enter, risky[:1]) is None


@pytest.mark.parametrize("words", ["Move to Trash", "Empty Trash…", "Move to Bin", "Empty Bin…"])
def test_the_bin_asks_like_the_trash(words: str) -> None:
    assert click_risk(Node("menu item", words), "") == "it deletes or cancels something"


def test_walks_stop_at_the_limit() -> None:
    found = walk([Ax("window", "Big", Rect(0, 0, 9, 9), [Ax("text", str(i)) for i in range(9)])],
                 read, limit=5)  # fmt: skip
    assert found.cut
    assert len(found.nodes) == 5


@pytest.mark.parametrize(
    ("opened", "text", "asks"),
    [(True, "Dear Ana, hi", True), (True, "x", False), (False, "Dear Ana, hi", False)],
)
async def test_typing_while_a_menu_is_open_asks_as_the_space_key_does(
    fake: FakeDesktop, desktops: Desktops, opened: bool, text: str, asks: bool
) -> None:
    app = fake.front()
    if opened:
        app.elements.append(Shown("menu item", "Delete Message", Rect(600, 20, 200, 40)))
    app.focus = next(i for i, e in enumerate(app.elements) if e.name == "Message")
    await started_task(desktops)
    _, ready = await prepared(desktops, "computer_type", ref="c2", text=text)
    assert ready.ask is asks


@pytest.mark.parametrize(
    ("name", "args"),
    [
        ("computer_type", {"ref": "c1", "text": "Dear Ana, hi"}),
        ("computer_press", {"keys": "enter"}),
    ],
)
async def test_a_menu_that_a_step_before_it_opened_stops_the_typing(
    fake: FakeDesktop, desktops: Desktops, name: str, args: dict[str, Any]
) -> None:
    """The steps of one reply are all checked before the first one runs."""
    app = fake.front()
    app.elements = [Shown("text field", "Search mail", Rect(150, 240, 300, 30), search=True)]
    app.elements[0].editable = name == "computer_type"
    app.focus = 0
    await started_task(desktops)
    tool, ready = await prepared(desktops, name, **args)
    assert not ready.ask
    app.elements.append(Shown("menu item", "Delete Message", Rect(600, 20, 200, 40)))
    with pytest.raises(DesktopError, match="changed"):
        await tool.handler(ready.args)


@pytest.mark.parametrize(
    ("name", "args"),
    [
        ("computer_click", {"ref": "c1", "element": "Next"}),
        ("computer_press", {"keys": "enter"}),
    ],
)
async def test_a_step_that_would_ask_by_now_is_not_done(
    fake: FakeDesktop, desktops: Desktops, name: str, args: dict[str, Any]
) -> None:
    """A step before it can bring up a button over the same place, or the window's own answer."""
    app = fake.front()
    app.elements = [Shown("button", "Next", Rect(300, 300, 60, 20))]
    app.focus = 0
    await started_task(desktops)
    tool, ready = await prepared(desktops, name, **args)
    assert not ready.ask
    app.elements.append(Shown("button", "Delete all", Rect(250, 280, 200, 60), default=True))
    with pytest.raises(DesktopError, match="changed"):
        await tool.handler(ready.args)
    assert not any("click" in line or "key" in line for line in fake.log)
