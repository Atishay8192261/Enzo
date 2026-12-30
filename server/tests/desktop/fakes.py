"""A desktop for tests (ADR 0035): apps with windows and elements that clicks and keys change,
drawn as coloured boxes, with a log of everything Enzo did to them."""

import contextlib
import io
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

from PIL import Image, ImageDraw

from enzo.desktop.base import (
    App,
    Button,
    Capture,
    Check,
    Combo,
    Node,
    Readiness,
    Rect,
    Tree,
    Window,
    same_app,
)


@dataclass
class Element:
    role: str
    name: str
    rect: Rect
    value: str = ""
    secure: bool = False
    editable: bool = False
    multiline: bool = False
    search: bool = False
    default: bool = False


@dataclass
class FakeApp:
    app: App
    title: str
    window: Rect
    elements: list[Element] = field(default_factory=list)
    focus: int | None = None
    #: The window's colour on screenshots.
    color: tuple[int, int, int] = (40, 120, 200)
    #: It shares no elements (an app without accessibility).
    blind: bool = False
    #: Its window is not there yet: it comes after this many more reads (an app that is opening),
    #: or never (-1: every window closed, as a Mac app goes on running).
    coming: int = 0


def postbox(pid: int = 101) -> FakeApp:
    """A mail-like app: To, Message, Password, a search box and a Send button."""
    return FakeApp(
        App("Postbox", pid, "org.example.postbox"),
        "New message",
        Rect(100, 100, 400, 300),
        [
            Element("text field", "To", Rect(150, 120, 300, 30), editable=True),
            Element("text field", "Message", Rect(150, 160, 300, 30), editable=True),
            Element("password field", "Password", Rect(150, 200, 300, 30), secure=True),
            Element(
                "text field", "Search mail", Rect(150, 240, 300, 30), editable=True, search=True
            ),
            Element("button", "Send", Rect(150, 330, 100, 30)),
            Element("button", "Save draft", Rect(300, 330, 100, 30)),
        ],
        color=(40, 120, 200),
    )


def messages(pid: int = 202) -> FakeApp:
    """Another app with a private conversation on screen."""
    return FakeApp(
        App("Messages", pid, "com.apple.MobileSMS"),
        "Mum",
        Rect(550, 100, 300, 300),
        [Element("text", "Your test results are in", Rect(560, 120, 280, 30))],
        color=(200, 40, 40),
    )


def terminal(pid: int = 303) -> FakeApp:
    return FakeApp(App("Terminal", pid, "com.apple.Terminal"), "enzo", Rect(0, 500, 500, 250))


class FakeStopKey:
    def __init__(self, on_stop: Callable[[], None]) -> None:
        self.on_stop = on_stop
        self.closed = False

    def close(self) -> None:
        self.closed = True


class FakeDesktop:
    """A 1000x800 screen. ``stack`` lists pids back to front; the last one is in front."""

    label = "Fake desktop"
    primary = "ctrl"

    def __init__(self, *apps: FakeApp, scale: float = 1.0) -> None:
        self.running: dict[int, FakeApp] = {a.app.pid: a for a in apps}
        self.stack: list[int] = [a.app.pid for a in apps]
        self.log: list[str] = []
        self.installable: dict[str, FakeApp] = {}
        self.missing: list[str] = []
        self.stop_key: FakeStopKey | None = None
        self.scale = scale
        self.closed = False
        #: Called after each input event (a test changes the screen "while Enzo works").
        self.after: Callable[[str], None] | None = None
        #: The system's windows in front of every app (macOS's Dock layer); drawn as nothing.
        self.overlays: list[Window] = []

    def front(self) -> FakeApp:
        return self.running[self.stack[-1]]

    def readiness(self) -> Readiness:
        if self.missing:
            return Readiness(self.label, tuple(Check(ok=False, line=m) for m in self.missing))
        return Readiness(self.label, (Check(ok=True, line="Fake desktop: ready"),))

    def screen(self) -> Rect:
        return Rect(0, 0, 1000, 800)

    def capture(self) -> Capture:
        w, h = round(1000 * self.scale), round(800 * self.scale)
        image = Image.new("RGB", (w, h), (90, 90, 90))
        draw = ImageDraw.Draw(image)
        s = self.scale

        def box(r: Rect) -> tuple[float, float, float, float]:
            return (r.x * s, r.y * s, (r.x + r.w) * s - 1, (r.y + r.h) * s - 1)

        draw.rectangle((0, 0, w - 1, 20 * s - 1), fill=(230, 230, 230))  # the menu bar
        for pid in self.stack:
            fake = self.running[pid]
            draw.rectangle(box(fake.window), fill=fake.color)
            for e in fake.elements:
                draw.rectangle(box(e.rect), fill=(255, 255, 255))
        out = io.BytesIO()
        image.save(out, format="PNG")
        return Capture(out.getvalue(), w, h, self.screen())

    def windows(self) -> list[Window]:
        found = [Window(-1, Rect(0, 0, 1000, 20), "Menubar", system=True), *self.overlays]
        found += [
            Window(pid, self.running[pid].window, self.running[pid].title)
            for pid in reversed(self.stack)
            if not self.running[pid].coming
        ]
        return found

    def apps(self) -> list[App]:
        return [a.app for a in self.running.values()]

    def frontmost(self) -> App | None:
        return self.front().app if self.stack else None

    def activate(self, app: App) -> None:
        self.log.append(f"front {app.name}")
        self.stack.remove(app.pid)
        self.stack.append(app.pid)

    def installed(self, name: str) -> str | None:
        found = next((a for a in self.installable.values() if same_app(name, a.app)), None)
        if found is not None:
            return found.app.name
        running = next((a for a in self.running.values() if same_app(name, a.app)), None)
        return running.app.name if running else None

    def launch(self, name: str) -> bool:
        running = next((a for a in self.running.values() if same_app(name, a.app)), None)
        if running is not None:  # as a click on its Dock icon: a window opens again
            running.coming = max(running.coming, 0)
            self.log.append(f"reopened {running.app.name}")
            return True
        found = next((k for k, a in self.installable.items() if same_app(name, a.app)), None)
        if found is None:
            return False
        fake = self.installable.pop(found)
        self.running[fake.app.pid] = fake
        self.stack.append(fake.app.pid)
        self.log.append(f"opened {fake.app.name}")
        return True

    def tree(self, app: App, limit: int) -> Tree | None:
        fake = self.running.get(app.pid)
        if fake is None or fake.blind:
            return None
        if fake.coming:
            fake.coming -= fake.coming > 0
            return Tree(app, "", ())
        nodes = [Node("window", fake.title, rect=fake.window, depth=0, key="/:window")]
        for i, e in enumerate(fake.elements[: limit - 1]):
            nodes.append(
                Node(
                    e.role,
                    e.name,
                    value=e.value or None,
                    rect=e.rect,
                    depth=1,
                    secure=e.secure,
                    editable=e.editable,
                    multiline=e.multiline,
                    focused=fake.focus == i,
                    default=e.default,
                    search=e.search,
                    key=f"/{i}:{e.role}",
                )
            )
        return Tree(app, fake.title, tuple(nodes))

    def element(self, name: str, app: FakeApp | None = None) -> Element:
        fake = app or self.front()
        return next(e for e in fake.elements if e.name == name)

    def _changed(self, what: str) -> None:
        self.log.append(what)
        if self.after is not None:
            self.after(what)

    def click(self, x: float, y: float, *, button: Button, count: int) -> None:
        pid = next((p for p in reversed(self.stack) if self.running[p].window.contains(x, y)), None)
        if pid is None:
            self._changed(f"clicked the desktop at {x:g},{y:g}")
            return
        fake = self.running[pid]
        if pid != self.stack[-1]:
            self.activate(fake.app)
        for i, e in enumerate(fake.elements):
            if e.rect.contains(x, y):
                if e.editable or e.secure:
                    fake.focus = i
                    self._changed(f"focused {e.name}")
                else:
                    self._changed(f"pressed {e.name}" + (" twice" if count == 2 else ""))
                return
        self._changed(f"clicked {fake.app.name} at {x:g},{y:g}")

    def type_text(self, text: str, stopped: Callable[[], bool]) -> None:
        fake = self.front()
        if fake.focus is None:
            self._changed(f"typed {text!r} nowhere")
            return
        e = fake.elements[fake.focus]
        e.value += text
        self._changed(f"typed into {e.name}")

    def press(self, combo: Combo) -> None:
        fake = self.front()
        focus = fake.elements[fake.focus] if fake.focus is not None else None
        if combo == Combo(frozenset({"ctrl"}), "a") and focus is not None:
            self._changed(f"selected all in {focus.name}")
            return
        if combo.key == "backspace" and focus is not None and not combo.mods:
            focus.value = ""
            self._changed(f"cleared {focus.name}")
            return
        if combo == Combo(frozenset({"shift"}), "enter") and focus is not None:
            focus.value += "\n"
            self._changed(f"line break in {focus.name}")
            return
        self._changed(f"key {combo.words()}" + (f" in {focus.name}" if focus else ""))

    def scroll(self, x: float, y: float, dy: int, dx: int) -> None:
        self._changed(f"scrolled {dy},{dx} at {x:g},{y:g}")

    def release(self) -> None:
        self.log.append("let go")

    def listen_stop(self, on_stop: Callable[[], None]) -> FakeStopKey:
        self.stop_key = FakeStopKey(on_stop)
        return self.stop_key

    def close(self) -> None:
        self.closed = True


#: The pid of the fake sign's process.
SIGN_PID = 4242


class FakeSigns:
    """The sign on the screen (#87): ``seen`` lists each change to what the screen shows."""

    def __init__(self, seen: list[str]) -> None:
        self.seen = seen
        self.shows: dict[str, object] = {}

    def sign(self, text: str | None) -> None:
        self._show("sign", text)

    def ring(self, rect: Rect | None) -> None:
        self._show("ring", rect)

    def _show(self, what: str, value: object) -> None:
        if self.shows.get(what) != value:
            self.shows[what] = value
            self.seen.append(f"{what} {value}")

    @contextlib.contextmanager
    def hidden(self) -> Iterator[None]:
        self.seen.append("hidden")
        yield
        self.seen.append("shown")

    def close(self) -> None:
        self.seen.append("closed")

    def pids(self) -> frozenset[int]:
        return frozenset({SIGN_PID})
