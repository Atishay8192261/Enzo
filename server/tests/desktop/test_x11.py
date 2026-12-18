"""The Linux backend on a real X server with a real GTK app (ADR 0035): Xvfb, the accessibility
bus, and Postbox (tests/desktop/postbox.py)."""

import asyncio
import importlib.util
import io
import os
import sys
import time
from collections.abc import Iterator

import pytest
from PIL import Image

# python-xlib is installed on Linux only (#83): skip elsewhere, but never on Linux CI.
if importlib.util.find_spec("Xlib") is None and not (
    os.environ.get("CI") and sys.platform == "linux"
):
    pytest.skip("python-xlib is installed on Linux only", allow_module_level=True)

from enzo.agent.loop import ApprovalNeeded, ToolFinished, TurnDone
from enzo.brain import Message
from enzo.desktop.base import App, Combo, parse_combo
from enzo.desktop.overlay import Overlay
from enzo.desktop.session import Desktops
from enzo.desktop.x11 import X11Backend
from enzo.images.store import ImageStore
from enzo.store.repository import Store
from tests.desktop.helpers import ScreenBrain, call, calls, drain, make_service, on, start
from tests.desktop.xdesk import XDesk


@pytest.fixture
def backend(x_env: XDesk) -> Iterator[X11Backend]:
    b = X11Backend(x_env.display)
    yield b
    b.release()
    b.close()


def postbox(b: X11Backend) -> App:
    apps = b.apps()
    found = next((a for a in apps if a.name == "Postbox"), None)
    assert found is not None, apps
    return found


def field(b: X11Backend, name: str) -> tuple[float, float]:
    tree = b.tree(postbox(b), 200)
    assert tree is not None
    node = next(n for n in tree.nodes if n.name == name and (n.editable or n.secure))
    assert node.rect is not None
    return node.rect.center


def clear(b: X11Backend) -> None:
    b.activate(postbox(b))
    time.sleep(0.2)
    for name in ("To", "Message", "Password"):
        b.click(*field(b, name), button="left", count=1)
        b.press(Combo(frozenset({"ctrl"}), "a"))
        b.press(Combo(frozenset(), "backspace"))
    time.sleep(0.2)


def values(b: X11Backend) -> dict[str, str | None]:
    tree = b.tree(postbox(b), 200)
    assert tree is not None
    return {n.name: n.value for n in tree.nodes if n.editable or n.secure}


def test_the_window_reads_with_labels_roles_and_a_password_field(backend: X11Backend) -> None:
    ready = backend.readiness()
    assert ready.ok, ready
    app = postbox(backend)
    assert app.bundle == "Postbox"
    tree = backend.tree(app, 200)
    assert tree is not None
    assert tree.window == "Postbox"
    shown = [(n.role, n.name) for n in tree.nodes if n.role != "container"]
    assert shown == [
        ("window", "Postbox"),
        ("text", "To"),
        ("text field", "To"),
        ("text", "Message"),
        ("text field", "Message"),
        ("text", "Password"),
        ("password field", "Password"),
        ("button", "Send"),
        ("text", "Nothing sent yet"),
    ]
    secret = next(n for n in tree.nodes if n.role == "password field")
    assert secret.secure
    assert secret.value is None  # a password field is never read
    (window,) = [w for w in backend.windows() if w.pid == app.pid]
    assert window.title == "Postbox"


def test_clicks_and_typing_reach_the_field_any_character(backend: X11Backend) -> None:
    clear(backend)
    backend.click(*field(backend, "Message"), button="left", count=1)
    backend.type_text("Grüße, café € — ok", lambda: False)
    backend.click(*field(backend, "To"), button="left", count=1)
    backend.type_text("bob@example.com", lambda: False)
    time.sleep(0.3)
    got = values(backend)
    assert got["To"] == "bob@example.com"
    assert got["Message"] == "Grüße, café € — ok"
    tree = backend.tree(postbox(backend), 200)
    assert tree is not None
    assert [n.name for n in tree.nodes if n.focused] == ["To"]
    frontmost = backend.frontmost()
    assert frontmost is not None
    assert frontmost.name == "Postbox"


def test_the_screenshot_hides_the_password_field_and_everything_but_the_app(
    backend: X11Backend, tmp_path: object
) -> None:
    desktops = Desktops(lambda: backend, settle_s=0.1)
    clear(backend)

    async def look() -> bytes:
        from enzo.desktop.session import DesktopTask  # noqa: PLC0415

        task = DesktopTask(conversation=__import__("uuid").uuid4(), task="t", apps=["Postbox"])
        task.current = postbox(backend)
        try:
            return await desktops.screenshot(task)
        finally:
            await desktops.close_all()

    png = asyncio.run(look())
    shot = Image.open(io.BytesIO(png)).convert("RGB")
    assert shot.size == (1280, 800)
    x, y = field(backend, "Password")
    assert shot.getpixel((round(x), round(y))) == (0, 0, 0)
    tx, ty = field(backend, "To")
    assert shot.getpixel((round(tx), round(ty))) != (0, 0, 0)  # an entry shows
    assert shot.getpixel((1200, 700)) == (0, 0, 0)  # no app's window there


def test_the_sign_shows_on_screen_takes_no_clicks_and_hides_for_a_screenshot(
    backend: X11Backend, x_env: XDesk
) -> None:
    # #87: the pill and the ring are real windows over the app that no click can land on, and
    # they are gone from the screen while Enzo takes a screenshot.
    from Xlib import X, display  # noqa: PLC0415 - Linux only, like the module
    from Xlib.ext import shape  # noqa: PLC0415

    tree = backend.tree(postbox(backend), 200)
    assert tree is not None
    to = next(n.rect for n in tree.nodes if n.name == "To" and n.editable)
    assert to is not None
    sign = Overlay(answer_s=5)
    pill = (640, 22)  # the middle of the pill, at the top of the 1280-wide screen
    d = display.Display(x_env.display)
    try:
        sign.sign("Enzo is using Postbox · esc stops")
        sign.ring(to)
        ours = [w for w in d.screen().root.query_tree().children if w.get_wm_name() == "Enzo"]
        assert len(ours) == 5  # the pill and the ring's four sides
        assert all(w.get_attributes().map_state == X.IsViewable for w in ours)
        assert all(w.shape_get_rectangles(shape.SK.Input).rectangles == [] for w in ours)
        shown = Image.open(io.BytesIO(backend.capture().png)).convert("RGB")
        assert shown.getpixel(pill) == (0x1F, 0x1F, 0x23)
        ring = shown.getpixel((round(to.x) - 5, round(to.y + to.h / 2)))
        assert ring == (0xFF, 0x9F, 0x0A)
        with sign.hidden():
            hidden = Image.open(io.BytesIO(backend.capture().png)).convert("RGB")
        assert hidden.getpixel(pill) != shown.getpixel(pill)
        assert hidden.getpixel((round(to.x) - 5, round(to.y + to.h / 2))) != ring
        # A click on the field inside the ring still reaches the app.
        clear(backend)
        backend.click(*to.center, button="left", count=1)
        backend.type_text("ok", lambda: False)
        time.sleep(0.3)
        assert values(backend)["To"] == "ok"
    finally:
        sign.close()
        d.close()


def test_esc_from_the_user_stops_but_enzos_own_esc_does_not(
    backend: X11Backend, x_env: XDesk
) -> None:
    stops: list[int] = []
    key = backend.listen_stop(lambda: stops.append(1))
    assert key is not None
    try:
        time.sleep(0.3)
        backend.press(parse_combo("escape"))  # Enzo closing a menu
        time.sleep(0.4)
        assert stops == []
        x_env.user_presses("Escape")
        for _ in range(30):
            if stops:
                break
            time.sleep(0.1)
        assert stops == [1]
    finally:
        key.close()


async def test_a_real_app_one_card_for_the_task_and_send_waits_for_its_own_yes(
    store: Store, backend: X11Backend, xdesk: XDesk, tmp_path: object
) -> None:
    await asyncio.to_thread(clear, backend)
    before = len(xdesk.sent())
    # With the real sign on the screen (#87): it never gets in the task's way.
    desktops = Desktops(lambda: backend, settle_s=0.2, signs=Overlay)
    brain = ScreenBrain(
        [
            start(),
            on("text field", "To", "computer_type", "t1", text="bob@example.com"),
            on("text field", "Message", "computer_type", "t2", text="Lunch at noon?"),
            on("password field", "Password", "computer_type", "p1", text="remembered-pass-1"),
            on("button", "Send", "computer_click", "k1", element="Send button"),
            Message.assistant("Sent to Bob."),
        ]
    )
    svc = make_service(store, brain, desktops, ImageStore(tmp_path / "images"))  # type: ignore[operator]
    chat = await store.create_conversation("main")
    try:
        first = await drain(await svc.send(chat, "write to Bob at bob@example.com: lunch at noon?"))
        (task,) = [e for e in first if isinstance(e, ApprovalNeeded)]
        await store.decide(chat, task.request.id, approved=True)
        steps = await drain(await svc.resume(chat))
        outcomes = [e.outcome for e in steps if isinstance(e, ToolFinished)]
        assert [o.status for o in outcomes] == ["ok", "ok", "ok", "failed"]
        assert "never from memory" in outcomes[-1].result.content
        (send,) = [e for e in steps if isinstance(e, ApprovalNeeded)]
        assert send.request.summary == "Click “Send” in Postbox: it sends or posts something"
        assert "To: bob@example.com" in (send.request.detail or "")
        assert len(xdesk.sent()) == before  # nothing sent yet
        assert len(await asyncio.to_thread(enzo_windows, xdesk)) == 5  # the pill and the ring
        await store.decide(chat, send.request.id, approved=True)
        end = await drain(await svc.resume(chat))
        assert isinstance(end[-1], TurnDone)
        assert end[-1].outcome.stop == "final_answer"
        sent = xdesk.sent()[before:]
        assert sent == [
            {
                "event": "send",
                "to": "bob@example.com",
                "message": "Lunch at noon?",
                "password": False,
            }
        ]
        assert not await asyncio.to_thread(enzo_windows, xdesk)  # the sign went with the task
    finally:
        await desktops.close_all()


def enzo_windows(xdesk: XDesk) -> list[object]:
    """The sign's windows on the screen now."""
    from Xlib import X, display  # noqa: PLC0415 - Linux only, like the module

    d = display.Display(xdesk.display)
    try:
        children = d.screen().root.query_tree().children
        return [
            w
            for w in children
            if w.get_wm_name() == "Enzo" and w.get_attributes().map_state == X.IsViewable
        ]
    finally:
        d.close()


def test_calls_on_a_missing_display_say_so(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    ready = X11Backend().readiness()
    assert not ready.ok
    assert "Wayland" in (ready.problem() or "")
    monkeypatch.delenv("WAYLAND_DISPLAY")
    assert "DISPLAY is not set" in (X11Backend().readiness().problem() or "")


_ = calls, call  # shared helpers, used by other desktop tests
