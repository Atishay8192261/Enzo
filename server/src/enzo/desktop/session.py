"""Enzo using the user's computer, one task at a time (ADR 0035).

- **One task, approved once:** what Enzo will do and which apps. Steps run in those apps only;
  another app asks first, and some apps are never driven (``rules.REFUSED``).
- **What the brain sees:** the front window's elements as text with refs (the accessibility
  tree), and, for a brain that can see, a screenshot where every window of an app outside the
  task and every password field is black. Everything on screen is untrusted data (§12.4).
- **Lifetime:** a task lives as long as its turn; it ends when the turn ends, when the user stops
  it (Esc in Enzo, or Esc anywhere while Enzo works), on a new message, and at shutdown. A task
  waiting for the user's yes stays for ``IDLE_CLOSE_S``. Apps stay open: only Enzo stops.
- **One worker thread** runs the backend: X11 and the accessibility APIs are not thread-safe.
"""

import asyncio
import contextlib
import hashlib
import io
import json
import logging
import secrets
import sys
import time
import uuid
from collections.abc import Awaitable, Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from PIL import Image, ImageDraw
from pydantic import BaseModel

from enzo.brain.config import VisionConfig
from enzo.browser.session import WAITING, hide_card_numbers
from enzo.context import ComputerInUse, Notice, notice_var
from enzo.desktop.base import (
    App,
    Backend,
    Button,
    Capture,
    Combo,
    DesktopError,
    Node,
    Readiness,
    Rect,
    StopKey,
    Tree,
    Window,
    same_app,
    window_at,
)
from enzo.desktop.overlay import NoSigns, Signs
from enzo.desktop.rules import refused, secret_of
from enzo.images.sizing import fit
from enzo.schedule.notify import Notify, silent
from enzo.tools.registry import ToolStoppedError, plain_words

log = logging.getLogger("enzo.desktop")

#: A task waiting for the user's yes keeps going this long, then ends.
IDLE_CLOSE_S = 600.0
#: Elements read from one window at most (a mailbox list can hold thousands).
MAX_NODES = 400
DEFAULT_CHARS = 10_000
#: Screenshots are scaled to fit this box (and every brain's vision limits), so all brains see
#: the same pixels and a point on the image maps to one point on the screen.
SHOT_EDGE = 1280
#: How long an app gets to show its window after opening.
OPEN_WAIT_S = 15.0
#: How long an app that is open gets to show a window.
WINDOW_WAIT_S = 5.0
#: After a step, a moment for the app to draw what it did.
SETTLE_S = 0.35
#: Told to the brain when a step left the window as it was: a click that did nothing looked like
#: one that worked, and smaller models made it again and again (#86).
UNCHANGED = (
    "The window reads the same as before this step. If it should have changed, do not repeat the "
    "step: look at the screen, or go another way (a menu, a shortcut, another element)."
)
#: Text typed per backend call: a stop is noticed between chunks.
TYPE_CHUNK = 40
#: The ring's size around a point with no element (points).
SPOT = 28.0


class ScreenView(BaseModel):
    """What the brain sees after each step: the front window's elements, with refs.

    ``screen`` lists the window's elements like ``- button "Send" [ref=c5]``: steps act on a
    ref. Password fields show only whether they are filled. All of it is the app's own text.
    """

    app: str
    window: str
    screen: str
    truncated: bool
    #: What happened along the way: an app Enzo brought back to the front, a window that closed.
    notes: list[str] = []


@dataclass(frozen=True, slots=True)
class Shot:
    """The latest screenshot's size, and the part of the screen it shows (for clicks by point)."""

    width: int
    height: int
    screen: Rect

    def to_screen(self, x: float, y: float) -> tuple[float, float]:
        if not (0 <= x < self.width and 0 <= y < self.height):
            msg = f"({x:g}, {y:g}) is outside the screenshot ({self.width}x{self.height})"
            raise DesktopError(msg)
        return (
            self.screen.x + x * self.screen.w / self.width,
            self.screen.y + y * self.screen.h / self.height,
        )


@dataclass(eq=False)
class DesktopTask:
    """One desktop task for one chat: the approved apps, the app Enzo works in, the refs."""

    conversation: uuid.UUID
    task: str
    apps: list[str]
    current: App | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    notes: list[str] = field(default_factory=list)
    closed: bool = False
    #: Closed because the user stopped it: a step cut off by that is "stopped".
    stopped: bool = False
    salt: bytes = field(default_factory=lambda: secrets.token_bytes(16))
    shot: Shot | None = None
    tree: Tree | None = None
    refs: dict[str, Node] = field(default_factory=dict)
    #: The last view the brain got, and whether Enzo has acted on the window since.
    viewed: tuple[str, str, str] | None = None
    acted: bool = False
    _ref_of: dict[str, str] = field(default_factory=dict)
    #: Where the sign goes: the chat of the turn that last used the task (a stop from the key
    #: comes from outside any turn, and still tells the chat).
    _tell: Callable[[Notice], None] | None = None

    def sign(self, app: str | None) -> None:
        """Show "Enzo is using your computer: <app>" in the chat (None: it stopped)."""
        self._tell = notice_var.get() or self._tell
        if self._tell is not None:
            self._tell(ComputerInUse(app))

    def approves(self, app: App) -> bool:
        return refused(app.name, app) is None and any(same_app(n, app) for n in self.apps)

    def allow(self, name: str) -> None:
        if name not in self.apps:
            self.apps.append(name)

    def note(self, text: str) -> None:
        if text not in self.notes:
            self.notes.append(text)

    def require_open(self) -> None:
        if self.closed:
            raise self.ended()

    def ended(self) -> Exception:
        if self.stopped:
            return ToolStoppedError("Stopped: the user stopped Enzo using the computer.")
        return DesktopError("the computer task has ended; start a new one to continue")

    def pin(self, *parts: object) -> str:
        """What a step was checked against, hashed with this task's salt: a step runs only if
        the screen still matches (§12.3), and a pin never shows what a field holds."""
        raw = json.dumps(parts, sort_keys=True, default=str).encode()
        return hashlib.sha256(self.salt + raw).hexdigest()[:24]

    def ref_for(self, node: Node) -> str:
        identity = f"{node.key}|{node.role}"
        ref = self._ref_of.get(identity)
        if ref is None:
            ref = f"c{len(self._ref_of) + 1}"
            self._ref_of[identity] = ref
        return ref

    def node(self, ref: str) -> Node:
        found = self.refs.get(ref)
        if found is None:
            msg = f"there is no element {ref} on the screen now; look again and use a current ref"
            raise DesktopError(msg)
        return found


class Desktops:
    """The computer's desktop for this gateway: at most one task at a time (one screen)."""

    def __init__(
        self,
        backend: Callable[[], Backend],
        *,
        visions: Sequence[VisionConfig] = (),
        notify_user: Notify = silent,
        notify_waiting: Notify = silent,
        idle_close_s: float = IDLE_CLOSE_S,
        settle_s: float = SETTLE_S,
        signs: Callable[[], Signs] = NoSigns,
    ) -> None:
        self._make = backend
        self._make_signs = signs
        self._signs: Signs | None = None
        self._backend: Backend | None = None
        self._visions = tuple(visions)
        self._notify_user = notify_user
        #: A card mid-task: on this computer only, where the user watches the app (#87).
        self._notify_waiting = notify_waiting
        self._idle_close_s = idle_close_s
        self._settle_s = settle_s
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="enzo-desktop")
        self._tasks: dict[uuid.UUID, DesktopTask] = {}
        self._idle: dict[uuid.UUID, asyncio.TimerHandle] = {}
        self._closing: set[asyncio.Task[object]] = set()
        self._stop_key: StopKey | None = None
        self._stop_turn: Callable[[uuid.UUID], Awaitable[bool]] | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    # -- the worker thread ----------------------------------------------------------------

    async def run[T](self, fn: Callable[[Backend], T]) -> T:
        """Run ``fn`` with the backend on the desktop thread."""
        loop = asyncio.get_running_loop()

        def call() -> T:
            if self._backend is None:
                self._backend = self._make()
            return fn(self._backend)

        try:
            return await loop.run_in_executor(self._pool, call)
        except DesktopError:
            raise
        except ToolStoppedError:
            raise
        except Exception as exc:
            first = str(exc).strip().split("\n", 1)[0] or type(exc).__name__
            raise DesktopError(plain_words(first, 200)) from exc

    async def readiness(self) -> Readiness:
        return await self.run(lambda b: b.readiness())

    @property
    def primary(self) -> str:
        """The modifier of everyday shortcuts here: Cmd on a Mac, Ctrl elsewhere."""
        if self._backend is not None:
            return self._backend.primary
        return "cmd" if sys.platform == "darwin" else "ctrl"

    def connect(self, stop_turn: Callable[[uuid.UUID], Awaitable[bool]]) -> None:
        """How the stop key stops the turn (the conversation service's ``stop``)."""
        self._stop_turn = stop_turn

    # -- tasks ------------------------------------------------------------------------------

    def get(self, conversation: uuid.UUID | None) -> DesktopTask:
        task = self._tasks.get(conversation) if conversation else None
        if task is None:
            msg = "Enzo is not using the computer in this chat; start a computer task first"
            raise DesktopError(msg)
        self._cancel_idle(task.conversation)
        return task

    def active(self, conversation: uuid.UUID) -> bool:
        return conversation in self._tasks

    async def start(self, conversation: uuid.UUID, task: str, apps: list[str]) -> DesktopTask:
        """Begin an approved task in its first app (opening it if needed)."""
        await self.close(conversation, why="replaced")
        if self._tasks:
            msg = "Enzo is using the computer for another chat; try again when that is done"
            raise DesktopError(msg)
        ready = await self.readiness()
        if (problem := ready.problem()) is not None:
            raise DesktopError(problem)
        started = DesktopTask(conversation, task, list(apps))
        self._tasks[conversation] = started
        self._loop = asyncio.get_running_loop()
        try:
            self._stop_key = await self.run(lambda b: b.listen_stop(self._key_pressed))
        except DesktopError:
            self._stop_key = None
        log.info("desktop.start", extra={"apps": len(apps), "stop_key": self._stop_key is not None})
        await self.switch(started, apps[0])
        name = started.current.name if started.current else apps[0]
        await self._notify_user("Enzo is using your computer", f"{name} · press Esc to stop it")
        return started

    async def close(self, conversation: uuid.UUID, *, why: str = "done") -> bool:
        """End a chat's task: Enzo lets go of every key and stops. True if one was open."""
        self._cancel_idle(conversation)
        task = self._tasks.pop(conversation, None)
        if task is None:
            return False
        task.closed = True
        task.stopped = why == "stopped"
        stop_key, self._stop_key = self._stop_key, None
        with contextlib.suppress(DesktopError):
            await self.run(lambda b: _let_go(b, stop_key))
        with contextlib.suppress(DesktopError):
            await self.run(lambda _b: self._drop_signs())
        log.info("desktop.close", extra={"why": why})
        task.sign(None)
        return True

    async def close_all(self) -> None:
        for conversation in list(self._tasks):
            await self.close(conversation, why="shutdown")
        backend, self._backend = self._backend, None
        if backend is not None:
            with contextlib.suppress(Exception):
                await asyncio.get_running_loop().run_in_executor(self._pool, backend.close)
        self._pool.shutdown(wait=False, cancel_futures=True)

    def _drop_signs(self) -> None:
        signs, self._signs = self._signs, None
        if signs is not None:
            signs.close()

    def _key_pressed(self) -> None:
        """The user pressed Esc somewhere (on the stop key's own thread)."""
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        loop.call_soon_threadsafe(self._stop_from_key)

    def _stop_from_key(self) -> None:
        for conversation in list(self._tasks):
            log.info("desktop.stop_key")
            job = (
                self._stop_turn(conversation)
                if self._stop_turn is not None
                else self.stop(conversation)
            )
            task = asyncio.ensure_future(job)
            self._closing.add(task)
            task.add_done_callback(self._closing.discard)

    # -- the turn's life (ConversationService hooks) ----------------------------------------

    async def turn_ended(self, conversation: uuid.UUID, stop: str | None) -> None:
        if conversation not in self._tasks:
            return
        if stop == "approval_pending":
            self._close_later(conversation)
            # The user follows Enzo in the app, not in the chat (#87).
            task = self._tasks[conversation]
            app = task.current.name if task.current else "Your computer"
            await self._notify_waiting(WAITING, f"{app} · approve or decline in Enzo")
            return
        await self.close(conversation, why="turn ended")

    async def moved_on(self, conversation: uuid.UUID) -> None:
        await self.close(conversation, why="moved on")

    async def stop(self, conversation: uuid.UUID) -> bool:
        return await self.close(conversation, why="stopped")

    def _close_later(self, conversation: uuid.UUID) -> None:
        self._cancel_idle(conversation)
        loop = asyncio.get_running_loop()

        def expire() -> None:
            self._idle.pop(conversation, None)
            task = loop.create_task(self.close(conversation, why="idle"))
            self._closing.add(task)
            task.add_done_callback(self._closing.discard)

        self._idle[conversation] = loop.call_later(self._idle_close_s, expire)

    def _cancel_idle(self, conversation: uuid.UUID) -> None:
        handle = self._idle.pop(conversation, None)
        if handle is not None:
            handle.cancel()

    # -- apps -------------------------------------------------------------------------------

    async def find(self, name: str) -> tuple[App | None, str | None]:
        """A running app by this name, else the installed one's name (None, None: neither)."""

        def look(b: Backend) -> tuple[App | None, str | None]:
            running = next((a for a in b.apps() if same_app(name, a)), None)
            if running is not None:
                return running, running.name
            return None, b.installed(name)

        return await self.run(look)

    async def switch(self, task: DesktopTask, name: str) -> App:
        """Bring an app of the task to the front, opening it if it is not running."""
        task.require_open()
        app, installed = await self.find(name)
        if app is None:
            if installed is None or not await self.run(lambda b: b.launch(name)):
                msg = f"there is no app called “{name}” on this computer"
                raise DesktopError(msg)
            app = await self._wait_for(name)
        task.current = app
        task.sign(app.name)
        await self.run(lambda b: b.activate(app))
        await self._show(task, sign=app.name)  # after the app came up, so the sign is above it
        await asyncio.sleep(self._settle_s)
        await self._window_up(app)
        return app

    async def _window_up(self, app: App) -> None:
        """Wait for the app's window: one that is opening has none yet, and the first view was
        empty. An app left running with every window closed is opened again, as a click on its
        Dock icon does. Without one in the end, the view says so."""

        def up(b: Backend) -> bool:
            tree = b.tree(app, MAX_NODES)
            if tree is not None:
                return bool(tree.nodes)
            return any(w.pid == app.pid for w in b.windows())  # it shares no elements

        if await self.run(up):
            return
        await self.run(lambda b: b.launch(app.name))
        deadline = time.monotonic() + WINDOW_WAIT_S
        while time.monotonic() < deadline:
            await asyncio.sleep(0.25)
            if await self.run(up):
                return

    async def _wait_for(self, name: str) -> App:
        deadline = time.monotonic() + OPEN_WAIT_S
        while time.monotonic() < deadline:
            app, _ = await self.find(name)
            if app is not None:
                return app
            await asyncio.sleep(0.25)
        msg = f"{name} did not open in {OPEN_WAIT_S:g} seconds"
        raise DesktopError(msg)

    async def front(self, task: DesktopTask) -> App:
        """The task's app, in front: Enzo brings it back if something else came up (the user
        went to Enzo to approve a step). An app that quit ends here with a plain error."""
        task.require_open()
        app = task.current
        if app is None:
            msg = "no app is open for this task; open one first"
            raise DesktopError(msg)

        pid = app.pid

        def check(b: Backend) -> tuple[bool, bool]:
            alive = any(a.pid == pid for a in b.apps())
            front = b.frontmost()
            return alive, front is not None and front.pid == pid

        alive, in_front = await self.run(check)
        if not alive:
            again, _ = await self.find(app.name)
            if again is None:
                msg = f"{app.name} is not open any more; open it again to go on"
                raise DesktopError(msg)
            task.current = app = again
            in_front = False
        if not in_front:
            target = app
            await self.run(lambda b: b.activate(target))
            await asyncio.sleep(self._settle_s)
            task.note(f"Enzo brought {app.name} back to the front.")
        task.sign(app.name)
        await self._show(task, sign=app.name)
        return app

    # -- what is on screen ------------------------------------------------------------------

    async def read(self, task: DesktopTask) -> Tree | None:
        """The front window of the task's app, read now (refs are given out by ``view``)."""
        app = await self.front(task)
        tree = await self.run(lambda b: b.tree(app, MAX_NODES))
        task.tree = tree
        return tree

    async def view(self, task: DesktopTask, max_chars: int = DEFAULT_CHARS) -> ScreenView:
        tree = await self.read(task)
        task.require_open()
        notes, task.notes = task.notes, []
        app = task.current.name if task.current else ""
        if tree is None:
            notes.append(
                f"{app} does not share its elements, so there are no refs: look at a "
                "screenshot and act by position."
            )
            task.refs = {}
            return ScreenView(app=app, window="", screen="", truncated=False, notes=notes)
        text, refs = render(tree, task)
        task.refs = refs
        now = (app, tree.window, text)
        if task.acted and task.viewed == now:
            notes.append(UNCHANGED)
        task.viewed, task.acted = now, False
        if not tree.nodes:
            notes.append(
                f"{app} shows no window. Open one from its menus or with a shortcut, such as "
                f"{self.primary}+n."
            )
        if tree.more:
            notes.append("A list or page in the window goes on past what shows: scroll for more.")
        cut = tree.cut or len(text) > max_chars
        if len(text) > max_chars:
            text = text[: text.rfind("\n", 0, max_chars) + 1 or max_chars]
        if cut:
            notes.append("The window has more than Enzo read: scroll, or read with more room.")
        return ScreenView(app=app, window=tree.window, screen=text, truncated=cut, notes=notes)

    async def screenshot(self, task: DesktopTask) -> bytes:
        """The screen as PNG, scaled for every brain: windows of apps outside the task and
        password fields are black (§12.5). Remembered for clicks by position."""
        await self.front(task)

        def take(b: Backend) -> tuple[Capture, list[Window], set[int], list[Rect]]:
            # The brain never sees Enzo's own sign, and the windows are read while it is away
            # too: macOS lists the sign's panels as overlays, which would be blacked out.
            with (self._signs or NoSigns()).hidden():
                capture = b.capture()
                windows = b.windows()
            mine = {a.pid for a in b.apps() if task.approves(a)}
            secret: list[Rect] = []
            for app in b.apps():
                if app.pid in mine:
                    tree = b.tree(app, MAX_NODES)
                    if tree is not None:
                        secret += [
                            n.rect for n in tree.nodes if n.rect and secret_of(n) is not None
                        ]
            return capture, windows, mine, secret

        capture, windows, mine, secret = await self.run(take)
        task.require_open()
        png, width, height = await asyncio.to_thread(
            masked_shot, capture, windows, mine, secret, self._visions
        )
        task.shot = Shot(width, height, capture.screen)
        # How image points map to the screen, for the laptop test (#86): points, the screen's
        # pixels per point (2 on Retina), and the size the brain got.
        screen = capture.screen
        log.info(
            "desktop.shot",
            extra={
                "screen": [screen.x, screen.y, screen.w, screen.h],
                "pixels": [capture.width, capture.height],
                "backing_scale": round(capture.width / screen.w, 3),
                "sent": [width, height],
            },
        )
        return png

    async def at(self, task: DesktopTask, x: float, y: float) -> tuple[App | None, Window | None]:
        """The app whose window is at this point on screen (None: no window, the desktop)."""

        ours = (self._signs or NoSigns()).pids()

        def find(b: Backend) -> tuple[App | None, Window | None]:
            windows = b.windows()
            window = window_at(windows, x, y, b.screen(), ours)
            if window is None:
                log.warning("desktop.no_window", extra={"x": x, "y": y, "windows": seen(windows)})
                return None, None
            if window.overlay:
                # A window of the system's own (a dialog, a notification, Spotlight) is in front:
                # the click would land in it, not in the app beneath (no app is approved for it).
                return None, window
            if window.helper and task.current is not None:
                return task.current, window
            return next((a for a in b.apps() if a.pid == window.pid), None), window

        return await self.run(find)

    # -- acting -----------------------------------------------------------------------------

    async def act(self, task: DesktopTask, step: Callable[[Backend], None]) -> None:
        """Run one step in the app, then give it a moment to draw what it did."""
        task.require_open()
        task.acted = True
        await self.run(step)
        if task.closed:
            raise task.ended()
        await asyncio.sleep(self._settle_s)

    async def click(
        self,
        task: DesktopTask,
        x: float,
        y: float,
        *,
        button: Button,
        count: int,
        around: Rect | None = None,
    ) -> None:
        """Click at a point; the ring shows ``around`` it (the element), or the point itself."""
        await self._show(task, ring=around or _spot(x, y))
        await self.act(task, lambda b: b.click(x, y, button=button, count=count))

    async def type(self, task: DesktopTask, text: str, into: Rect | None = None) -> None:
        """Type text: lines are joined with Shift+Enter, a line break that never sends. The
        ring shows the field ``into`` when it is known."""
        if into is not None:
            await self._show(task, ring=into)

        def typing(b: Backend) -> None:
            for i, line in enumerate(text.split("\n")):
                if i:
                    b.press(Combo(frozenset({"shift"}), "enter"))
                for start in range(0, len(line), TYPE_CHUNK):
                    if task.closed:
                        return
                    b.type_text(line[start : start + TYPE_CHUNK], lambda: task.closed)

        await self.act(task, typing)

    async def press(self, task: DesktopTask, combo: Combo, times: int = 1) -> None:
        def pressing(b: Backend) -> None:
            for _ in range(times):
                if task.closed:
                    return
                b.press(combo)

        await self.act(task, pressing)

    async def scroll(self, task: DesktopTask, x: float, y: float, dy: int, dx: int) -> None:
        await self._show(task, ring=_spot(x, y))
        await self.act(task, lambda b: b.scroll(x, y, dy, dx))

    # -- the sign on the screen (#87) --------------------------------------------------------

    async def _show(
        self, task: DesktopTask, *, sign: str | None = None, ring: Rect | None = None
    ) -> None:
        """Show on the screen itself which app Enzo uses, and where it acts next. The sign is
        made, used and closed on the desktop thread only, so a closed task never brings it
        back."""

        def show(_b: Backend) -> None:
            if task.closed:
                return
            signs = self._signs = self._signs or self._make_signs()
            if sign is not None:
                signs.sign(f"Enzo is using {plain_words(sign, 40)} · esc stops")
            if ring is not None:
                signs.ring(ring)

        await self.run(show)


def _spot(x: float, y: float) -> Rect:
    """A small square around a point, for a step that has no element (a click by position)."""
    return Rect(x - SPOT / 2, y - SPOT / 2, SPOT, SPOT)


def _let_go(backend: Backend, stop_key: StopKey | None) -> None:
    backend.release()
    if stop_key is not None:
        stop_key.close()


#: Roles shown with a quoted name and a ref; containers only when they have a name.
_QUIET = {"container"}


def render(tree: Tree, task: DesktopTask) -> tuple[str, dict[str, Node]]:
    """The window as the brain reads it: one element per line, indented, with refs. Password
    fields never show what they hold; card numbers in the window keep their last four digits."""
    lines: list[str] = []
    refs: dict[str, Node] = {}
    shown: list[int] = []  # depths of the shown ancestors of the current element
    for node in tree.nodes:
        while shown and shown[-1] >= node.depth:
            shown.pop()
        if node.depth == 0 and node.role in ("window", "dialog"):  # its title is the header
            continue
        if node.role in _QUIET and not node.name:
            continue
        line = "  " * len(shown) + f"- {node.role}"
        if node.name:
            line += f' "{plain_words(node.name, 120)}"'
        if node.rect is not None:
            ref = task.ref_for(node)
            refs[ref] = node
            line += f" [ref={ref}]"
        flags = [
            f
            for f, on in (
                ("focused", node.focused),
                ("disabled", not node.enabled),
                ("default", node.default),
            )
            if on
        ]
        if flags:
            line += f" ({', '.join(flags)})"
        if node.secure:
            line += ": filled (hidden)" if node.value else ""
        elif node.value:
            line += f": {plain_words(node.value, 300)}"
        lines.append(line)
        shown.append(node.depth)
    return hide_card_numbers("\n".join(lines)), refs


def shot_size(width: int, height: int, visions: Sequence[VisionConfig]) -> tuple[int, int]:
    """The size every brain gets a screenshot at: within ``SHOT_EDGE`` and each brain's vision
    limits, so no brain's copy is scaled again and positions mean the same to all of them."""
    scale = min(1.0, SHOT_EDGE / max(width, height))
    w, h = max(round(width * scale), 1), max(round(height * scale), 1)
    for vision in visions:
        w, h = fit(w, h, vision)
    return w, h


def seen(windows: Sequence[Window]) -> list[dict[str, object]]:
    """Windows as a log shows them: owner, pid, frame and kind; never titles (they can hold
    an email's subject)."""

    def kind(w: Window) -> str:
        flags = (("system", w.system), ("helper", w.helper), ("overlay", w.overlay))
        return next((name for name, on in flags if on), "app")

    return [
        {
            "owner": w.owner,
            "pid": w.pid,
            "rect": [w.rect.x, w.rect.y, w.rect.w, w.rect.h],
            "kind": kind(w),
        }
        for w in windows
    ]


def masked_shot(
    capture: Capture,
    windows: Sequence[Window],
    mine: set[int],
    secret: Sequence[Rect],
    visions: Sequence[VisionConfig],
) -> tuple[bytes, int, int]:
    """Black out everything but the task's apps (and the system's menu bar), and every password
    field; then scale. ``windows`` are front to back, so a window in front covers those behind."""
    image = Image.open(io.BytesIO(capture.png)).convert("RGB")
    sx = image.width / capture.screen.w
    sy = image.height / capture.screen.h

    def box(r: Rect) -> tuple[float, float, float, float]:
        return (
            (r.x - capture.screen.x) * sx,
            (r.y - capture.screen.y) * sy,
            (r.x - capture.screen.x + r.w) * sx - 1,
            (r.y - capture.screen.y + r.h) * sy - 1,
        )

    keep = Image.new("L", image.size, 0)
    draw = ImageDraw.Draw(keep)
    for window in reversed(windows):  # back to front
        if window.overlay and window.rect.covers(capture.screen):
            continue  # a see-through layer (the Dock's): blacking it would black out everything
        visible = window.system or window.helper or window.pid in mine
        draw.rectangle(box(window.rect), fill=255 if visible else 0)
    for rect in secret:
        draw.rectangle(box(rect), fill=0)
    black = Image.new("RGB", image.size, (0, 0, 0))
    shown = Image.composite(image, black, keep)
    w, h = shot_size(image.width, image.height, visions)
    if (w, h) != shown.size:
        shown = shown.resize((w, h), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    shown.save(out, format="PNG", optimize=True)
    return out.getvalue(), w, h
