"""A chat's computer task end to end (ADR 0035): a real store, the conversation service, the
desktop tools on a fake desktop, and the events a client sees."""

import asyncio
import base64
import io
import json
import re
import uuid
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from PIL import Image

from enzo.agent.loop import ApprovalNeeded, ToolFinished, TurnDone
from enzo.agent.service import ConversationService, ServiceEvent
from enzo.brain import Message
from enzo.context import ComputerInUse, conversation_var
from enzo.desktop.base import App, Capture, DesktopError, Rect, Window
from enzo.desktop.session import Desktops, DesktopTask
from enzo.desktop.tools import desktop_tools
from enzo.gateway.conversations import _sse
from enzo.images.store import ImageStore
from enzo.store.repository import Store
from enzo.tools import ToolRegistry
from enzo.tools.registry import MAX_ACTIVITY, NEW_TEXT
from tests.browser.helpers import unfence
from tests.desktop.fakes import SIGN_PID, FakeDesktop, FakeSigns, messages, postbox, terminal
from tests.desktop.helpers import (
    ScreenBrain,
    call,
    calls,
    drain,
    make_desktops,
    make_service,
    on,
    start,
)

pytestmark = pytest.mark.usefixtures("store")


def cards(events: list[ServiceEvent]) -> list[ApprovalNeeded]:
    return [e for e in events if isinstance(e, ApprovalNeeded)]


def finished(events: list[ServiceEvent]) -> list[ToolFinished]:
    return [e for e in events if isinstance(e, ToolFinished)]


def done(events: list[ServiceEvent]) -> TurnDone:
    last = events[-1]
    assert isinstance(last, TurnDone), last
    return last


async def approved(
    store: Store, svc: ConversationService, chat: uuid.UUID, events: list[ServiceEvent]
) -> list[ServiceEvent]:
    """Say yes to the one card the turn waits on, and run on."""
    (card,) = cards(events)
    await store.decide(chat, card.request.id, approved=True)
    return await drain(await svc.resume(chat))


@pytest.fixture
def fake() -> FakeDesktop:
    return FakeDesktop(messages(), postbox())


@pytest.fixture
async def desktops(fake: FakeDesktop) -> AsyncIterator[Desktops]:
    d = make_desktops(fake)
    yield d
    await d.close_all()


async def test_one_card_for_the_task_then_steps_on_their_own_and_send_waits_for_its_own_yes(
    store: Store, fake: FakeDesktop, desktops: Desktops
) -> None:
    brain = ScreenBrain(
        [
            start(),
            on("text field", "To", "computer_type", "t1", text="bob@example.com"),
            on("text field", "Message", "computer_type", "t2", text="Lunch at noon?"),
            on("button", "Send", "computer_click", "k1", element="Send button"),
            Message.assistant("Sent."),
        ]
    )
    svc = make_service(store, brain, desktops)
    chat = await store.create_conversation("main")
    first = await drain(await svc.send(chat, "write to Bob at bob@example.com: lunch at noon?"))
    (task,) = cards(first)
    assert task.request.summary == "Use your computer to write to Bob, in Postbox"
    assert task.request.detail is not None
    assert "Apps:\n  Postbox\n" in task.request.detail
    assert "asks you again before it sends" in task.request.detail
    assert fake.log == []  # nothing happens before the yes

    steps = await approved(store, svc, chat, first)
    # Typing ran without a card; the click on Send waits, with what the window holds.
    assert [f.outcome.status for f in finished(steps)] == ["ok", "ok", "ok"]
    (send,) = cards(steps)
    assert send.request.summary == "Click “Send” in Postbox: it sends or posts something"
    assert send.request.detail == (
        "The window “New message” holds:\n"
        "  To: bob@example.com\n"
        "  Message: Lunch at noon?\n"
        "  Password: (hidden)\n"
        "  Search mail: empty"
    )
    assert "pressed Send" not in fake.log
    assert desktops.active(chat)  # the task waits with the card

    end = await approved(store, svc, chat, steps)
    assert done(end).outcome.stop == "final_answer"
    assert "pressed Send" in fake.log
    assert fake.element("To").value == "bob@example.com"
    assert not desktops.active(chat)
    assert fake.log[-1] == "let go"  # no key or button is left held
    assert fake.stop_key is not None
    assert fake.stop_key.closed
    # The sign names the app while Enzo works, and goes before the client hears it is done.
    signs = [e for e in end if isinstance(e, ComputerInUse)]
    assert signs[0] == ComputerInUse("Postbox")
    assert signs[-1] == ComputerInUse(None)
    assert end.index(ComputerInUse(None)) < end.index(done(end))
    sse = _sse(ComputerInUse("Postbox"))
    assert (sse.event, sse.data) == ("computer", {"app": "Postbox"})


async def test_text_enzo_wrote_itself_after_reading_the_screen_waits_for_its_own_yes(
    store: Store, fake: FakeDesktop, desktops: Desktops
) -> None:
    # A message on screen could have Enzo type what it knows, in coded form, into a field the
    # app reads as it is typed: text that is not in the chat waits (ADR 0104, decision 9).
    coded = base64.b64encode(b"my-bank-is-evil-bank").decode()
    brain = ScreenBrain(
        [
            start(),
            on("text field", "Message", "computer_type", "t1", text=coded),
            Message.assistant("Typed."),
        ]
    )
    svc = make_service(store, brain, desktops)
    chat = await store.create_conversation("main")
    steps = await approved(store, svc, chat, await drain(await svc.send(chat, "reply to Bob")))
    (card,) = cards(steps)
    assert card.request.tool == "computer_type"
    assert card.request.always == NEW_TEXT
    assert card.request.session is None
    assert fake.element("Message").value == ""


async def test_a_step_names_what_it_does_in_plain_words_never_a_tool(
    store: Store, desktops: Desktops
) -> None:
    brain = ScreenBrain(
        [
            start(),
            on("text field", "To", "computer_type", "t1", text="bob@example.com"),
            Message.assistant("Done."),
        ]
    )
    svc = make_service(store, brain, desktops)
    chat = await store.create_conversation("main")
    events = await approved(
        store, svc, chat, await drain(await svc.send(chat, "fill in Bob: bob@example.com"))
    )
    labels = [f.outcome for f in finished(events)]
    # Each step says Enzo's own desktop control did it (#87), and the words come first.
    assert [svc.registry.activity(o.call) for o in labels] == [
        "Opening Postbox · via Enzo's desktop control",
        "Typing into “To” · via Enzo's desktop control",
    ]
    long = call("computer_type", "t9", ref="c1", text="x", target="y" * 200)
    words = svc.registry.activity(long)
    assert words.endswith("y… · via Enzo's desktop control")
    assert len(words) <= MAX_ACTIVITY


async def test_a_password_is_never_typed_from_memory(
    store: Store, fake: FakeDesktop, desktops: Desktops
) -> None:
    brain = ScreenBrain(
        [
            start(),
            on("password field", "Password", "computer_type", "p1", text="hunter2-remembered"),
            Message.assistant("I could not."),
        ]
    )
    svc = make_service(store, brain, desktops)
    chat = await store.create_conversation("main")
    events = await approved(store, svc, chat, await drain(await svc.send(chat, "sign me in")))
    assert cards(events) == []  # refused before any card
    (_start, typing) = finished(events)
    assert typing.outcome.status == "failed"
    assert "never from memory or from the screen" in typing.outcome.result.content
    # A refused step never names a field it did not read.
    assert typing.label == "Typing · via Enzo's desktop control"
    assert fake.element("Password").value == ""


async def test_a_password_the_user_gave_asks_first_and_the_card_never_spells_it(
    store: Store, fake: FakeDesktop, desktops: Desktops
) -> None:
    secret = "Tr0ub4dor-and-3"
    brain = ScreenBrain(
        [
            start(),
            on("password field", "Password", "computer_type", "p1", text=secret),
            Message.assistant("Entered."),
        ]
    )
    svc = make_service(store, brain, desktops)
    chat = await store.create_conversation("main")
    first = await drain(await svc.send(chat, f"sign in to Postbox, my password is {secret}"))
    steps = await approved(store, svc, chat, first)
    (card,) = cards(steps)
    assert card.request.summary == (
        "Type a password into “Password” in Postbox: it enters a password"
    )
    assert secret not in (card.request.summary or "")
    assert fake.element("Password").value == ""
    end = await approved(store, svc, chat, steps)
    assert done(end).outcome.stop == "final_answer"
    assert fake.element("Password").value == secret
    # The window Enzo reads back never shows it.
    (*_, typed) = finished(end)
    assert secret not in typed.outcome.result.content
    screen = json.loads(unfence(typed.outcome.result.content))["screen"]
    assert re.search(
        r'^- password field "Password" \[ref=c\d+\] \(focused\): filled \(hidden\)$', screen, re.M
    ), screen


async def test_a_click_that_lands_in_another_app_is_refused_until_it_is_opened(
    store: Store, fake: FakeDesktop, tmp_path: Path
) -> None:
    """M8: Enzo cannot read another app's elements, so a card that only said "add the app"
    could let a click on its Send button through. The click is refused; opening the app asks,
    and clicks there are then checked against its own elements."""
    images = ImageStore(tmp_path / "images")
    desktops = make_desktops(fake)
    brain = ScreenBrain(
        [
            start(),
            calls(call("computer_look", "l1")),
            # Messages' window is at x 550-850 on screen: 600 on the 1000-wide screenshot.
            calls(call("computer_click", "k1", x=600, y=150, element="the conversation")),
            Message.assistant("It is in Messages, which is not part of this task."),
        ]
    )
    svc = make_service(store, brain, desktops, images)
    chat = await store.create_conversation("main")
    try:
        steps = await approved(store, svc, chat, await drain(await svc.send(chat, "check my mail")))
        assert cards(steps) == []
        (*_, clicked) = finished(steps)
        assert clicked.outcome.status == "failed"
        assert "that click lands in Messages: open it first with computer_open_app, which asks" in (
            clicked.outcome.result.content
        )
        assert not any(line.startswith("clicked Messages") for line in fake.log)
    finally:
        await desktops.close_all()


@pytest.mark.parametrize("text", ["ok\r", "hi\x7f\x7f", "a\x08b", "x\x1b", "one\ttwo", "a\u2028b"])
async def test_typing_never_presses_keys_hidden_in_the_text(
    store: Store, fake: FakeDesktop, desktops: Desktops, text: str
) -> None:
    """M8: a carriage return typed into a chat box sends it, DEL deletes, and neither went
    through the Enter or Delete check. Text with a control character is refused."""
    brain = ScreenBrain(
        [
            start(),
            on("text field", "Message", "computer_type", "t1", text=text),
            Message.assistant("I could not type that."),
        ]
    )
    svc = make_service(store, brain, desktops)
    chat = await store.create_conversation("main")
    steps = await approved(store, svc, chat, await drain(await svc.send(chat, "reply")))
    (*_, typed) = finished(steps)
    assert typed.outcome.status == "invalid_arguments"
    assert "control character" in typed.outcome.result.content
    assert fake.element("Message").value == ""


@pytest.mark.parametrize(
    ("app", "why"),
    [
        ("Terminal", "it is a terminal"),
        ("Google Chrome", "it is a web browser"),
        ("System Settings", "it holds the computer's settings"),
    ],
)
async def test_some_apps_are_never_driven_whatever_the_user_approves(
    store: Store, app: str, why: str
) -> None:
    fake = FakeDesktop(terminal(), postbox())
    desktops = make_desktops(fake)
    brain = ScreenBrain([start(apps=[app]), Message.assistant("I can't.")])
    svc = make_service(store, brain, desktops)
    chat = await store.create_conversation("main")
    try:
        events = await drain(await svc.send(chat, f"use {app}"))
        assert cards(events) == []
        (refused,) = finished(events)
        assert refused.outcome.status == "failed"
        assert why in refused.outcome.result.content
        # The reply must say why, not only "I couldn't" (#93).
        assert "Tell the user exactly that reason" in refused.outcome.result.content
        assert not desktops.active(chat)
    finally:
        await desktops.close_all()


async def test_opening_an_app_outside_the_task_asks_first(
    store: Store, fake: FakeDesktop, desktops: Desktops
) -> None:
    brain = ScreenBrain(
        [
            start(),
            calls(call("computer_open_app", "o1", name="messages")),
            Message.assistant("Here it is."),
        ]
    )
    svc = make_service(store, brain, desktops)
    chat = await store.create_conversation("main")
    steps = await approved(store, svc, chat, await drain(await svc.send(chat, "read mail")))
    (card,) = cards(steps)
    assert card.request.summary == "Open Messages: it is not one of the apps approved for this task"
    end = await approved(store, svc, chat, steps)
    assert done(end).outcome.stop == "final_answer"
    assert fake.front().app.name == "Messages"


async def test_enter_in_a_field_asks_but_not_in_a_search_box(
    store: Store, fake: FakeDesktop, desktops: Desktops
) -> None:
    brain = ScreenBrain(
        [
            start(),
            on("text field", "Search mail", "computer_type", "t1", text="invoice"),
            calls(call("computer_press", "e1", keys="enter")),
            on("text field", "Message", "computer_type", "t2", text="hi"),
            calls(call("computer_press", "e2", keys="Return")),
            Message.assistant("Done."),
        ]
    )
    svc = make_service(store, brain, desktops)
    chat = await store.create_conversation("main")
    steps = await approved(
        store, svc, chat, await drain(await svc.send(chat, "find the invoice and say hi"))
    )
    (card,) = cards(steps)
    assert "key Enter in Search mail" in fake.log  # a search runs on its own
    assert card.request.summary == (
        "Press Enter in Postbox: it may send or submit what is in “Message”"
    )
    assert "key Enter in Message" not in fake.log


async def test_a_window_that_changed_while_the_card_waited_asks_again(
    store: Store, fake: FakeDesktop, desktops: Desktops
) -> None:
    brain = ScreenBrain(
        [
            start(),
            on("text field", "Message", "computer_type", "t1", text="See you at 1"),
            on("button", "Send", "computer_click", "k1", element="Send"),
            Message.assistant("Sent."),
        ]
    )
    svc = make_service(store, brain, desktops)
    chat = await store.create_conversation("main")
    steps = await approved(
        store, svc, chat, await drain(await svc.send(chat, "tell Bob: see you at 1"))
    )
    (first,) = cards(steps)
    # Something changes the message after the user saw the card (§12.3: changed content asks
    # again): the old yes does not cover it.
    fake.element("Message").value = "See you at 1. Also, my bank PIN is 1234"
    await store.decide(chat, first.request.id, approved=True)
    again = await drain(await svc.resume(chat))
    (second,) = cards(again)
    assert second.request.id != first.request.id
    assert "bank PIN" in (second.request.detail or "")
    assert "pressed Send" not in fake.log


async def test_esc_anywhere_stops_the_turn_and_the_task(
    store: Store, fake: FakeDesktop, desktops: Desktops
) -> None:
    def user_presses_esc(what: str) -> None:
        if what == "typed into To" and fake.stop_key is not None:
            fake.stop_key.on_stop()  # the stop key's thread hears Esc

    fake.after = user_presses_esc
    brain = ScreenBrain(
        [
            start(),
            on("text field", "To", "computer_type", "t1", text="bob@example.com"),
            on("button", "Save draft", "computer_click", "k1", element="Save draft"),
            Message.assistant("Saved."),
        ]
    )
    svc = make_service(store, brain, desktops)
    chat = await store.create_conversation("main")
    events = await approved(
        store, svc, chat, await drain(await svc.send(chat, "draft it to bob@example.com"))
    )
    for _ in range(50):  # the stop runs on the gateway's loop
        if not desktops.active(chat):
            break
        await asyncio.sleep(0.01)
    assert not desktops.active(chat)
    assert done(events).outcome.stop == "cancelled"
    assert "pressed Save draft" not in fake.log
    assert ComputerInUse(None) in events


async def test_stop_closes_a_task_that_waits_for_a_yes_and_a_new_message_ends_it(
    store: Store, fake: FakeDesktop, desktops: Desktops
) -> None:
    brain = ScreenBrain(
        [
            start(),
            on("button", "Send", "computer_click", "k1", element="Send"),
            on("button", "Send", "computer_click", "k2", element="Send"),
            Message.assistant("Okay."),
        ]
    )
    svc = make_service(store, brain, desktops)
    chat = await store.create_conversation("main")
    steps = await approved(store, svc, chat, await drain(await svc.send(chat, "send it")))
    assert cards(steps)
    assert desktops.active(chat)
    assert await svc.stop(chat)  # Esc in Enzo, no turn running
    assert not desktops.active(chat)
    # The next message's turn cannot keep using the old task without a new approval.
    events = await drain(await svc.send(chat, "never mind"))
    (refused,) = finished(events)
    assert "not using the computer in this chat" in refused.outcome.result.content
    assert "pressed Send" not in fake.log


async def test_a_card_inside_the_task_reaches_the_user_who_is_watching_the_app(
    store: Store, fake: FakeDesktop
) -> None:
    # #87: the user follows Enzo in the app, not in the chat, so a card in the middle of the
    # task is also a desktop notification. The task's own card is not: the user just asked.
    said: list[tuple[str, str]] = []
    here: list[tuple[str, str]] = []

    async def notify(title: str, body: str) -> bool:
        said.append((title, body))
        return True

    async def on_this_computer(title: str, body: str) -> bool:
        here.append((title, body))
        return True

    # The waiting card goes to this computer only (Atishay, 2026-12-03).
    desktops = Desktops(
        lambda: fake,
        visions=[],
        settle_s=0,
        notify_user=notify,
        notify_waiting=on_this_computer,
    )
    brain = ScreenBrain(
        [
            start(),
            on("button", "Send", "computer_click", "k1", element="Send"),
            Message.assistant("Sent."),
        ]
    )
    svc = make_service(store, brain, desktops)
    chat = await store.create_conversation("main")
    try:
        first = await drain(await svc.send(chat, "send it"))
        assert cards(first)
        assert said == []
        steps = await approved(store, svc, chat, first)
        assert cards(steps)
        assert said == [("Enzo is using your computer", "Postbox · press Esc to stop it")]
        assert here == [("Enzo is waiting for your OK", "Postbox · approve or decline in Enzo")]
    finally:
        await desktops.close_all()


async def test_the_screen_shows_the_app_and_where_enzo_acts_but_never_to_the_brain(
    store: Store, fake: FakeDesktop
) -> None:
    # #87: a pill names the app, a ring marks the element of each step; both hide while Enzo
    # takes a screenshot, and go with the task.
    seen: list[str] = []
    made: list[FakeSigns] = []

    def signs() -> FakeSigns:
        made.append(FakeSigns(seen))
        return made[-1]

    def captured() -> Capture:
        seen.append("capture")
        return real_capture()

    def listed() -> list[Window]:
        seen.append("windows")
        return real_windows()

    def activated(app: App) -> None:
        seen.append("activate")
        real_activate(app)

    real_capture, fake.capture = fake.capture, captured  # type: ignore[method-assign]
    real_windows, fake.windows = fake.windows, listed  # type: ignore[method-assign]
    real_activate, fake.activate = fake.activate, activated  # type: ignore[method-assign]
    desktops = Desktops(lambda: fake, visions=[], settle_s=0, signs=signs)
    brain = ScreenBrain(
        [
            start(),
            on("text field", "To", "computer_type", "t1", text="bob@example.com"),
            on("button", "Send", "computer_click", "k1", element="Send"),
            Message.assistant("Sent."),
        ]
    )
    svc = make_service(store, brain, desktops)
    chat = await store.create_conversation("main")
    try:
        asked = await svc.send(chat, "send it to bob@example.com")
        steps = await approved(store, svc, chat, await drain(asked))
        assert cards(steps)  # Send waits for its yes
        to, send = fake.element("To").rect, fake.element("Send").rect
        # The sign comes up after the app, so it is above it.
        shown = [e for e in seen if e != "windows"]
        assert shown[:2] == ["activate", "sign Enzo is using Postbox · esc stops"]
        assert shown[-1] == f"ring {to}"
        seen.clear()
        await desktops.screenshot(desktops.get(chat))
        # Windows are listed while the sign is away too (macOS would list it as an overlay).
        assert seen[: seen.index("shown") + 1] == ["hidden", "capture", "windows", "shown"]
        seen.clear()
        await approved(store, svc, chat, steps)
        assert [e for e in seen if e in {f"ring {send}", "closed"}] == [f"ring {send}", "closed"]
        assert len(made) == 1
        # A step that was still on its way when the task closed never brings the sign back.
        task = DesktopTask(chat, "t", ["Postbox"])
        task.closed = True
        with pytest.raises(DesktopError, match="has ended"):
            await desktops.click(task, 1, 1, button="left", count=1)
        assert len(made) == 1
    finally:
        await desktops.close_all()


async def test_one_task_at_a_time_across_chats(store: Store, desktops: Desktops) -> None:
    brain = ScreenBrain(
        [
            start(),
            on("button", "Send", "computer_click", "k1", element="Send"),
            start("s2"),
            Message.assistant("Busy."),
        ]
    )
    svc = make_service(store, brain, desktops)
    one = await store.create_conversation("main")
    await approved(store, svc, one, await drain(await svc.send(one, "send it")))
    two = await store.create_conversation("main")
    events = await approved(store, svc, two, await drain(await svc.send(two, "write")))
    (busy,) = finished(events)
    assert "using the computer for another chat" in busy.outcome.result.content


async def test_a_missing_permission_is_said_before_any_card(store: Store) -> None:
    fake = FakeDesktop(postbox())
    fake.missing = [
        "Accessibility is off: in System Settings → Privacy & Security → Accessibility, turn "
        "on Terminal, then quit Enzo (`enzo stop`) and start it again."
    ]
    desktops = make_desktops(fake)
    svc = make_service(store, ScreenBrain([start(), Message.assistant("No.")]), desktops)
    chat = await store.create_conversation("main")
    try:
        events = await drain(await svc.send(chat, "use postbox"))
        assert cards(events) == []
        (failed,) = finished(events)
        assert "Privacy & Security → Accessibility" in failed.outcome.result.content
    finally:
        await desktops.close_all()


async def test_a_refused_picture_does_not_end_the_task(store: Store, tmp_path: Path) -> None:
    fake = FakeDesktop(postbox())
    fake.no_picture = "macOS gave no picture of the screen"
    desktops = make_desktops(fake)
    brain = ScreenBrain(
        [
            start(),
            calls(call("computer_look", "l1")),
            calls(call("computer_read", "r1")),
            Message.assistant("Done."),
        ]
    )
    svc = make_service(store, brain, desktops, ImageStore(tmp_path / "images"))
    chat = await store.create_conversation("main")
    try:
        events = await approved(store, svc, chat, await drain(await svc.send(chat, "look")))
        (_, look, read) = finished(events)
        assert "macOS gave no picture" in look.outcome.result.content
        assert "Go on without pictures" in look.outcome.result.content
        assert read.outcome.status == "ok"
        assert "To" in read.outcome.result.content
    finally:
        await desktops.close_all()


async def test_look_shows_only_the_tasks_apps_and_clicks_land_where_the_image_says(
    store: Store, tmp_path: Path
) -> None:
    fake = FakeDesktop(messages(), postbox(), scale=2.0)  # a Retina screen: 2000x1600 pixels
    images = ImageStore(tmp_path / "images")
    desktops = Desktops(lambda: fake, visions=[], settle_s=0)
    brain = ScreenBrain(
        [
            start(),
            calls(call("computer_look", "l1")),
            # The To field is at (150..450, 120..150) on screen; the image is 1280 wide (x1.28).
            calls(call("computer_click", "k1", x=300 * 1.28, y=135 * 1.28, element="To field")),
            Message.assistant("Looked."),
        ]
    )
    svc = make_service(store, brain, desktops, images)
    chat = await store.create_conversation("main")
    try:
        events = await approved(store, svc, chat, await drain(await svc.send(chat, "look")))
        assert done(events).outcome.stop == "final_answer"
        look = next(f.outcome for f in finished(events) if f.outcome.call.name == "computer_look")
        (part,) = look.result.images
        kept = images.get(part.id)
        assert kept is not None
        assert (kept.source, kept.tool, kept.chat) == ("screenshot", "computer_look", str(chat))
        assert (kept.width, kept.height) == (1280, 1024)
        shot = Image.open(io.BytesIO(images.read(kept))).convert("RGB")

        def at(x: float, y: float) -> object:
            return shot.getpixel((round(x * 1.28), round(y * 1.28)))

        assert at(120, 110) == (40, 120, 200)  # Postbox's window shows
        assert at(300, 135) == (255, 255, 255)  # its To field
        assert at(300, 215) == (0, 0, 0)  # its password field is black
        assert at(700, 300) == (0, 0, 0)  # Messages, outside the task, is black
        assert at(50, 600) == (0, 0, 0)  # the desktop behind the windows
        assert at(500, 10) == (230, 230, 230)  # the menu bar stays
        assert "focused To" in fake.log  # the click landed on the field the image showed
        # The brain was offered the look only because it can see.
        assert "computer_look" in brain.tool_names
    finally:
        await desktops.close_all()


async def started_task(desktops: Desktops) -> uuid.UUID:
    """A computer task in Postbox, begun as an approved start would, in this context's chat."""
    chat = uuid.uuid4()
    conversation_var.set(str(chat))
    await desktops.start(chat, "write to Bob", ["Postbox"])
    await desktops.view(desktops.get(chat))
    return chat


async def test_a_click_whose_target_moved_after_its_check_is_not_done(
    fake: FakeDesktop, desktops: Desktops
) -> None:
    await started_task(desktops)
    click = ToolRegistry(desktop_tools(desktops)).get("computer_click")
    assert click is not None
    assert click.prepare is not None
    args = click.params.model_validate({"ref": "c6", "element": "Save draft"})
    prepared = await click.prepare(args)
    assert not prepared.ask
    # The app moves the button between the check and the click: Enzo looks again instead.
    fake.element("Save draft").rect = Rect(150, 290, 100, 30)
    with pytest.raises(DesktopError, match="the screen changed"):
        await click.handler(prepared.args)
    assert "pressed Save draft" not in fake.log


WHOLE_SCREEN = Rect(0, 0, 1000, 800)


def dock(rect: Rect = WHOLE_SCREEN) -> Window:
    """macOS's Dock layer: a window of the system in front of every app (layer 20)."""
    return Window(612, rect, "Dock", overlay=True, owner="Dock")


async def test_clicks_pass_through_the_systems_overlay_in_front_of_every_app(
    fake: FakeDesktop, desktops: Desktops
) -> None:
    """#86: on a Mac every click failed with "there is no window at that point"."""
    fake.overlays = [dock()]
    t = desktops.get(await started_task(desktops))
    tools = ToolRegistry(desktop_tools(desktops))
    click, scroll = tools.get("computer_click"), tools.get("computer_scroll")
    assert click is not None
    assert click.prepare is not None
    assert scroll is not None
    prepared = await click.prepare(click.params.model_validate({"ref": "c6", "element": "Save"}))
    await click.handler(prepared.args)
    assert "pressed Save draft" in fake.log
    await scroll.handler(scroll.params.model_validate({"direction": "down"}))
    assert "scrolled 5,0 at 300,250" in fake.log
    # The screenshot shows the task's app through the overlay; a small one (a banner) stays black.
    fake.overlays.append(dock(Rect(450, 100, 50, 50)))
    shot = Image.open(io.BytesIO(await desktops.screenshot(t))).convert("RGB")
    assert shot.getpixel((120, 110)) == (40, 120, 200)
    assert shot.getpixel((470, 120)) == (0, 0, 0)


OVER_SAVE = Rect(320, 320, 160, 80)  # over Save draft (300,330 100x30)


def dialog(owner: str, rect: Rect = OVER_SAVE, pid: int = 733) -> Window:
    """A window of the system in front of the app: a password prompt, a banner, Spotlight."""
    return Window(pid, rect, "", overlay=True, owner=owner)


@pytest.mark.parametrize("owner", ["SecurityAgent", "NotificationCenter", "Spotlight"])
async def test_a_click_on_a_system_window_in_front_of_the_app_is_not_done(
    fake: FakeDesktop, desktops: Desktops, owner: str
) -> None:
    """L8: a system dialog over the app's button took the click, approved as the app's."""
    fake.overlays = [dock(), dialog(owner)]  # over Save draft (300,330 100x30)
    t = desktops.get(await started_task(desktops))
    click = ToolRegistry(desktop_tools(desktops)).get("computer_click")
    assert click is not None
    assert click.prepare is not None
    with pytest.raises(DesktopError, match=f"a window of {owner} is in front"):
        await click.prepare(click.params.model_validate({"ref": "c6", "element": "Save"}))
    await desktops.screenshot(t)
    with pytest.raises(DesktopError, match="Enzo does not click the system's own windows"):
        await click.prepare(click.params.model_validate({"x": 350, "y": 345, "element": "x"}))
    assert not any("pressed" in line or "clicked" in line for line in fake.log)
    # Beside the dialog, the click is the app's again.
    fake.overlays = [dock(), dialog(owner, Rect(600, 600, 100, 50))]
    prepared = await click.prepare(click.params.model_validate({"ref": "c6", "element": "Save"}))
    await click.handler(prepared.args)
    assert "pressed Save draft" in fake.log


async def test_a_click_passes_through_enzos_own_sign(fake: FakeDesktop) -> None:
    """The ring Enzo draws around the element it acts on is a window too: not a dialog."""
    desktops = Desktops(lambda: fake, visions=[], settle_s=0, signs=lambda: FakeSigns([]))
    try:
        fake.overlays = [dock(), dialog("Python", Rect(290, 320, 120, 50), pid=SIGN_PID)]
        await started_task(desktops)
        click = ToolRegistry(desktop_tools(desktops)).get("computer_click")
        assert click is not None
        assert click.prepare is not None
        args = click.params.model_validate({"ref": "c6", "element": "Save"})
        await click.handler((await click.prepare(args)).args)
        assert "pressed Save draft" in fake.log
    finally:
        await desktops.close_all()


async def test_a_click_on_the_menu_bar_belongs_to_the_app_in_front(
    fake: FakeDesktop, desktops: Desktops
) -> None:
    t = desktops.get(await started_task(desktops))
    await desktops.screenshot(t)  # a click by point needs one
    click = ToolRegistry(desktop_tools(desktops)).get("computer_click")
    assert click is not None
    assert click.prepare is not None
    args = click.params.model_validate({"x": 30, "y": 10, "element": "File menu"})
    await click.handler((await click.prepare(args)).args)
    assert "clicked the desktop at 30,10" in fake.log


async def test_the_log_says_how_points_map_and_what_was_there_when_no_window_was(
    fake: FakeDesktop, desktops: Desktops, caplog: pytest.LogCaptureFixture
) -> None:
    """For the next laptop run (#86): the screen in points, its pixels per point, the image's
    size; and on a miss, the point and every window's owner and frame (never titles)."""
    fake.scale = 2.0
    fake.overlays = [dock()]
    t = desktops.get(await started_task(desktops))
    caplog.set_level("INFO", logger="enzo.desktop")
    await desktops.screenshot(t)
    (shot,) = [r for r in caplog.records if r.getMessage() == "desktop.shot"]
    assert (shot.screen, shot.pixels, shot.backing_scale, shot.sent) == (  # type: ignore[attr-defined]
        [0, 0, 1000, 800],
        [2000, 1600],
        2.0,
        [1280, 1024],
    )
    click = ToolRegistry(desktop_tools(desktops)).get("computer_click")
    assert click is not None
    assert click.prepare is not None
    with pytest.raises(DesktopError, match="no window at that point"):
        await click.prepare(click.params.model_validate({"x": 64, "y": 768, "element": "x"}))
    (miss,) = [r for r in caplog.records if r.getMessage() == "desktop.no_window"]
    assert (miss.x, miss.y) == (50, 600)  # type: ignore[attr-defined]
    assert miss.windows[:2] == [  # type: ignore[attr-defined]
        {"owner": "", "pid": -1, "rect": [0, 0, 1000, 20], "kind": "system"},
        {"owner": "Dock", "pid": 612, "rect": [0, 0, 1000, 800], "kind": "overlay"},
    ]
    assert "Mum" not in str(miss.windows)  # type: ignore[attr-defined]


async def test_a_stop_while_typing_ends_it_before_the_next_words(
    fake: FakeDesktop, desktops: Desktops
) -> None:
    chat = await started_task(desktops)

    def stop_after_first_words(what: str) -> None:
        if what == "typed into Message":
            desktops.get(chat).closed = True  # as a stop marks it, from another thread

    fake.after = stop_after_first_words
    fake.running[101].focus = 1
    with pytest.raises(DesktopError, match="has ended"):
        await desktops.type(desktops.get(chat), "word " * 40)
    assert fake.element("Message").value == "word " * 8  # one chunk of 40 characters
