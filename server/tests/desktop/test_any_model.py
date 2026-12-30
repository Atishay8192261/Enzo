"""What let a model down in a laptop task was often Enzo (#86): a view with nothing in it, a step
that did nothing and did not say so, a menu it could not see, a job cut short. Each is the same
for every model, so it is checked here without one."""

import uuid
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field

import pytest

from enzo.agent.loop import SCREEN_STEPS, TurnDone, TurnOutcome
from enzo.agent.service import ConversationService
from enzo.brain import Message
from enzo.desktop.base import Node, Rect
from enzo.desktop.rules import target_at
from enzo.desktop.session import Desktops
from enzo.desktop.tools import desktop_tools
from enzo.desktop.walk import Element, walk
from enzo.store.repository import Store
from enzo.tools import ToolRegistry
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


def test_walks_stop_at_the_limit() -> None:
    found = walk([Ax("window", "Big", Rect(0, 0, 9, 9), [Ax("text", str(i)) for i in range(9)])],
                 read, limit=5)  # fmt: skip
    assert found.cut
    assert len(found.nodes) == 5
