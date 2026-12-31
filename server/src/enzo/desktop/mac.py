"""The macOS desktop (ADR 0035), through Apple's own APIs via PyObjC 13:

- **Screen:** ``screencapture`` (the main display) after ``CGPreflightScreenCaptureAccess``;
  windows from ``CGWindowListCopyWindowInfo`` (owner, bounds, front to back).
- **Elements:** the accessibility API (``AXUIElement``): the focused window of an app, its
  elements' roles, labels, values and frames; ``AXSecureTextField`` marks password fields.
- **Input:** Quartz events (``CGEventPost``): mouse, keys by virtual key code, and text as
  Unicode strings (any keyboard layout).
- **Apps:** ``NSRunningApplication`` and the window list; ``open -a`` opens one.
- **Stop key:** an event tap on the session sees Esc pressed anywhere (passing it on to the app).

Permissions (System Settings → Privacy & Security): **Screen & System Audio Recording** for
screenshots, **Accessibility** for elements, input and the stop key. macOS gives them to the
app Enzo was started from (Terminal, iTerm…): that is the app to turn on.

Verified against PyObjC 13.1's metadata (signatures and constants); run on a Mac by the laptop
test (docs/ops/desktop.md).
"""
# ruff: noqa: N814, N817 - Apple's framework names, shortened as Apple's docs do

import contextlib
import functools
import io
import logging
import os
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import AppKit
import ApplicationServices as AX
import CoreFoundation as CF
import psutil
import Quartz
from PIL import Image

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
    app_key,
)
from enzo.desktop.mac_windows import window_of

log = logging.getLogger("enzo.desktop")

SCREEN_SETTINGS = "System Settings → Privacy & Security → Screen & System Audio Recording"
SETTINGS_PAGE = "x-apple.systempreferences:com.apple.preference.security"
ACCESS_SETTINGS = "System Settings → Privacy & Security → Accessibility"
#: Seconds an app may take to answer an accessibility question.
AX_TIMEOUT_S = 1.0
#: A screenshot takes under a second. About once a month macOS asks the user again first (15 and
#: later; no app can turn that off), and an answer may never come: a task does not wait for it.
SHOT_S = 8.0
NO_PICTURE = (
    "macOS gave no picture of the screen: it may be asking the user on that Mac to allow Enzo again"
)
KEY_PAUSE_S = 0.006

#: Virtual key codes (HIToolbox Events.h, the US layout's positions).
_KEYCODES = {
    "enter": 0x24,
    "tab": 0x30,
    "space": 0x31,
    "backspace": 0x33,
    "escape": 0x35,
    "delete": 0x75,
    "home": 0x73,
    "end": 0x77,
    "pageup": 0x74,
    "pagedown": 0x79,
    "left": 0x7B,
    "right": 0x7C,
    "down": 0x7D,
    "up": 0x7E,
    "f1": 0x7A,
    "f2": 0x78,
    "f3": 0x63,
    "f4": 0x76,
    "f5": 0x60,
    "f6": 0x61,
    "f7": 0x62,
    "f8": 0x64,
    "f9": 0x65,
    "f10": 0x6D,
    "f11": 0x67,
    "f12": 0x6F,
    **dict(zip("asdfhgzxcv", (0, 1, 2, 3, 4, 5, 6, 7, 8, 9), strict=True)),
    **dict(zip("bqwerty", (0x0B, 0x0C, 0x0D, 0x0E, 0x0F, 0x10, 0x11), strict=True)),
    **dict(zip("123465=97-80]ou[ip", range(0x12, 0x24), strict=True)),
    **dict(zip("lj'k;\\,/nm.", range(0x25, 0x30), strict=True)),
    "`": 0x32,
}
_MOD_CODES = {"cmd": 0x37, "shift": 0x38, "alt": 0x3A, "ctrl": 0x3B, "fn": 0x3F}
_MOD_FLAGS = {
    "cmd": Quartz.kCGEventFlagMaskCommand,
    "shift": Quartz.kCGEventFlagMaskShift,
    "alt": Quartz.kCGEventFlagMaskAlternate,
    "ctrl": Quartz.kCGEventFlagMaskControl,
    "fn": Quartz.kCGEventFlagMaskSecondaryFn,
}
#: Characters typed with Shift on the US layout, for shortcuts like cmd+? (cmd+shift+/).
_SHIFTED = dict(zip('~!@#$%^&*()_+{}|:"<>?', "`1234567890-=[]\\;',./", strict=True))

_ROLES = {
    "AXButton": "button",
    "AXTextField": "text field",
    "AXTextArea": "text area",
    "AXStaticText": "text",
    "AXCheckBox": "checkbox",
    "AXRadioButton": "radio button",
    "AXPopUpButton": "pop-up button",
    "AXComboBox": "combo box",
    "AXMenuButton": "menu button",
    "AXMenuItem": "menu item",
    "AXMenuBarItem": "menu",
    "AXMenu": "menu",
    "AXLink": "link",
    "AXImage": "image",
    "AXRow": "row",
    "AXCell": "cell",
    "AXSlider": "slider",
    "AXIncrementor": "stepper",
    "AXDisclosureTriangle": "disclosure triangle",
    "AXHeading": "heading",
    "AXWindow": "window",
    "AXSheet": "dialog",
    "AXTabGroup": "tabs",
    "AXToolbar": "toolbar",
    "AXDateField": "date field",
    "AXColorWell": "color well",
}
_SUBROLES = {
    "AXSecureTextField": "password field",
    "AXSearchField": "search field",
    "AXTabButton": "tab",
    "AXSwitch": "switch",
    "AXDialog": "dialog",
    "AXCloseButton": "button",
}
_EDITABLE = {"AXTextField", "AXTextArea", "AXComboBox"}
_ATTRS = [
    "AXRole",
    "AXSubrole",
    "AXTitle",
    "AXDescription",
    "AXValue",
    "AXPlaceholderValue",
    "AXEnabled",
    "AXPosition",
    "AXSize",
    "AXChildren",
    "AXTitleUIElement",
]


def _ax_value(value: Any) -> Any:
    """A value the accessibility API returned, or None when it is an error placeholder."""
    if value is None:
        return None
    with contextlib.suppress(Exception):
        is_value = CF.CFGetTypeID(value) == AX.AXValueGetTypeID()
        if is_value and AX.AXValueGetType(value) == AX.kAXValueAXErrorType:
            return None
    return value


def _point(value: Any, kind: int) -> Any:
    value = _ax_value(value)
    if value is None:
        return None
    ok, out = AX.AXValueGetValue(value, kind, None)
    return out if ok else None


def _attr(element: Any, name: str) -> Any:
    err, value = AX.AXUIElementCopyAttributeValue(element, name, None)
    return _ax_value(value) if err == AX.kAXErrorSuccess else None


def _regular(pid: int) -> bool:
    """An app in the Dock (not the Dock itself, a menu bar extra or a background service)."""
    running = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
    if running is None:
        return False
    return bool(running.activationPolicy() == AppKit.NSApplicationActivationPolicyRegular)


def responsible_app() -> str | None:
    """The app this process was started from (Terminal, iTerm2…): macOS asks it for the
    permissions. None when the parent is gone (a background service)."""
    with contextlib.suppress(psutil.Error):
        for proc in psutil.Process().parents():
            exe = proc.exe()
            if ".app/Contents/MacOS/" in exe:
                return Path(exe.split(".app/Contents/MacOS/", 1)[0]).name
    return None


def _may_see_screen() -> bool:
    """Whether Screen Recording is on. macOS tells a program only what held at its start: when that
    was no, a new one is asked, so nobody has to restart Enzo after turning it on."""
    if Quartz.CGPreflightScreenCaptureAccess():
        return True
    look = "import Quartz, sys; sys.exit(not Quartz.CGPreflightScreenCaptureAccess())"
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        asked = [sys.executable, "-I", "-c", look]
        done = subprocess.run(asked, capture_output=True, timeout=15, check=False)  # noqa: S603
        return done.returncode == 0
    return False


class MacBackend:
    """The Mac's main display, its apps and input."""

    label = "macOS"
    primary = "cmd"

    def __init__(self) -> None:
        self._system = AX.AXUIElementCreateSystemWide()
        AX.AXUIElementSetMessagingTimeout(self._system, AX_TIMEOUT_S)
        self._workspace = AppKit.NSWorkspace.sharedWorkspace()

    def close(self) -> None:
        return None

    # -- permissions --------------------------------------------------------------------------

    def readiness(self) -> Readiness:
        who = responsible_app() or "the app you start Enzo from (Terminal, iTerm…)"
        access_ok = bool(AX.AXIsProcessTrusted())
        screen_ok = _may_see_screen()
        # Enzo's own app stands there since 0.4.2; before, the user turned on their terminal.
        turn_on = f"turn on {who}" + (" (not your terminal any more)" if who == "Enzo" else "")
        access = (
            Check(ok=True, line=f"Accessibility: allowed ({who})")
            if access_ok
            else Check(ok=False, line=f"Accessibility is off: in {ACCESS_SETTINGS}, {turn_on}.")
        )
        screen = (
            Check(ok=True, line=f"Screen Recording: allowed ({who})", needed=False)
            if screen_ok
            else Check(
                ok=False,
                line=f"Screen Recording is off: in {SCREEN_SETTINGS}, {turn_on}.",
                needed=False,
            )
        )
        return Readiness(self.label, (access, screen))

    def ask(self) -> bool:
        if not AX.AXIsProcessTrusted():
            # Asking puts Enzo in the list, so that there is a switch to turn on.
            AX.AXIsProcessTrustedWithOptions({AX.kAXTrustedCheckOptionPrompt: False})
            page = "Privacy_Accessibility"
        elif not _may_see_screen():
            Quartz.CGRequestScreenCaptureAccess()
            page = "Privacy_ScreenCapture"
        else:
            return False
        command = ["/usr/bin/open", f"{SETTINGS_PAGE}?{page}"]
        subprocess.run(command, capture_output=True, timeout=15, check=False)  # noqa: S603
        return True

    # -- what is on screen --------------------------------------------------------------------

    def screen(self) -> Rect:
        bounds = Quartz.CGDisplayBounds(Quartz.CGMainDisplayID())
        return Rect(bounds.origin.x, bounds.origin.y, bounds.size.width, bounds.size.height)

    def capture(self) -> Capture:
        screen = self.screen()
        with tempfile.TemporaryDirectory(prefix="enzo-shot-") as folder:
            path = Path(folder) / "screen.png"
            command = ["/usr/sbin/screencapture", "-x", "-m", "-t", "png", str(path)]
            with contextlib.suppress(subprocess.TimeoutExpired):  # its question is open
                subprocess.run(command, capture_output=True, timeout=SHOT_S, check=False)  # noqa: S603
            if not path.exists():
                raise OSError(NO_PICTURE)
            png = path.read_bytes()
        with Image.open(io.BytesIO(png)) as image:
            width, height = image.size
        return Capture(png, width, height, screen)

    def windows(self) -> list[Window]:
        options = (
            Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements
        )
        infos = Quartz.CGWindowListCopyWindowInfo(options, Quartz.kCGNullWindowID) or ()
        regular = functools.cache(_regular)
        return [w for info in infos if (w := window_of(info, regular)) is not None]

    def apps(self) -> list[App]:
        # The workspace's list only updates while a main run loop runs (Enzo's runs asyncio),
        # so apps are also found by their windows.
        pids = {w.pid for w in self.windows() if not w.system}
        with contextlib.suppress(Exception):
            for running in self._workspace.runningApplications():
                if running.activationPolicy() == AppKit.NSApplicationActivationPolicyRegular:
                    pids.add(int(running.processIdentifier()))
        apps = []
        for pid in sorted(pids):
            running = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
            if running is None or running.isTerminated():
                continue
            if running.activationPolicy() != AppKit.NSApplicationActivationPolicyRegular:
                continue
            name = str(running.localizedName() or "")
            if name:
                apps.append(App(name, pid, str(running.bundleIdentifier() or "") or None))
        return apps

    def frontmost(self) -> App | None:
        focused = _attr(self._system, "AXFocusedApplication")
        pid = None
        if focused is not None:
            err, found = AX.AXUIElementGetPid(focused, None)
            pid = int(found) if err == AX.kAXErrorSuccess else None
        if pid is None:
            front = self._workspace.frontmostApplication()
            pid = int(front.processIdentifier()) if front is not None else None
        return next((a for a in self.apps() if a.pid == pid), None) if pid else None

    def activate(self, app: App) -> None:
        element = AX.AXUIElementCreateApplication(app.pid)
        AX.AXUIElementSetAttributeValue(element, "AXFrontmost", True)
        for _ in range(10):
            front = self.frontmost()
            if front is not None and front.pid == app.pid:
                return
            time.sleep(0.05)
        target = ["-b", app.bundle] if app.bundle else ["-a", app.name]
        subprocess.run(["/usr/bin/open", *target], capture_output=True, timeout=15, check=False)  # noqa: S603

    # -- apps that are not running --------------------------------------------------------------

    def installed(self, name: str) -> str | None:
        want = app_key(name)
        roots = [
            Path("/Applications"),
            Path("/Applications/Utilities"),
            Path("/System/Applications"),
            Path("/System/Applications/Utilities"),
            Path.home() / "Applications",
        ]
        for root in roots:
            with contextlib.suppress(OSError):
                for bundle in root.glob("*.app"):
                    if app_key(bundle.stem) == want:
                        return bundle.stem
        return None

    def launch(self, name: str) -> bool:
        found = self.installed(name)
        if found is None:
            return False
        done = subprocess.run(  # noqa: S603 - Apple's own tool
            ["/usr/bin/open", "-a", found], capture_output=True, timeout=15, check=False
        )
        return done.returncode == 0

    # -- elements ---------------------------------------------------------------------------------

    def tree(self, app: App, limit: int) -> Tree | None:
        element = AX.AXUIElementCreateApplication(app.pid)
        AX.AXUIElementSetMessagingTimeout(element, AX_TIMEOUT_S)
        # Electron and Chromium apps build their tree only when asked (as for screen readers).
        with contextlib.suppress(Exception):
            AX.AXUIElementSetAttributeValue(element, "AXManualAccessibility", True)
        window = _attr(element, "AXFocusedWindow") or _attr(element, "AXMainWindow")
        if window is None:
            windows: Any = _attr(element, "AXWindows") or ()
            window = windows[0] if len(windows) else None
        if window is None:
            return None if _attr(element, "AXRole") is None else Tree(app, "", ())
        focus = _attr(element, "AXFocusedUIElement")
        default = _attr(window, "AXDefaultButton")
        nodes: list[Node] = []
        cut = False

        def visit(el: Any, depth: int, path: str) -> None:
            nonlocal cut
            if len(nodes) >= limit:
                cut = True
                return
            err, values = AX.AXUIElementCopyMultipleAttributeValues(el, _ATTRS, 0, None)
            if err != AX.kAXErrorSuccess or values is None:
                return
            got = dict(zip(_ATTRS, (_ax_value(v) for v in values), strict=False))
            node = _node(got, el, depth, path, focus, default)
            if node is None:
                return
            nodes.append(node)
            for i, child in enumerate(got.get("AXChildren") or ()):
                visit(child, depth + 1, f"{path}/{i}")

        visit(window, 0, "")
        title = nodes[0].name if nodes else ""
        return Tree(app, title, tuple(nodes), cut)

    # -- input ------------------------------------------------------------------------------

    def _post(self, event: Any) -> None:
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)

    def click(self, x: float, y: float, *, button: Button, count: int) -> None:
        kinds = {
            "left": (Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp, 0),
            "right": (Quartz.kCGEventRightMouseDown, Quartz.kCGEventRightMouseUp, 1),
            "middle": (Quartz.kCGEventOtherMouseDown, Quartz.kCGEventOtherMouseUp, 2),
        }
        down, up, number = kinds[button]
        at = Quartz.CGPointMake(x, y)
        self._post(Quartz.CGEventCreateMouseEvent(None, Quartz.kCGEventMouseMoved, at, 0))
        time.sleep(0.02)
        for n in range(1, count + 1):
            for kind in (down, up):
                event = Quartz.CGEventCreateMouseEvent(None, kind, at, number)
                Quartz.CGEventSetIntegerValueField(event, Quartz.kCGMouseEventClickState, n)
                self._post(event)
            time.sleep(0.03)

    def type_text(self, text: str, stopped: Callable[[], bool]) -> None:
        for char in text:
            if stopped():
                return
            units = len(char.encode("utf-16-le")) // 2
            for down in (True, False):
                event = Quartz.CGEventCreateKeyboardEvent(None, 0, down)
                Quartz.CGEventKeyboardSetUnicodeString(event, units, char)
                self._post(event)
            time.sleep(KEY_PAUSE_S)

    def press(self, combo: Combo) -> None:
        mods = set(combo.mods)
        key = combo.key
        if key in _SHIFTED:
            key, mods = _SHIFTED[key], mods | {"shift"}
        code = _KEYCODES.get(key.lower())
        if code is None:
            msg = f"Enzo cannot press “{combo.key}” on a Mac"
            raise OSError(msg)
        if key.isupper():
            mods.add("shift")
        flags = 0
        for m in mods:
            flags |= _MOD_FLAGS[m]
        for m in mods:  # modifiers down first, as a person presses them
            self._post(Quartz.CGEventCreateKeyboardEvent(None, _MOD_CODES[m], True))
        for down in (True, False):
            event = Quartz.CGEventCreateKeyboardEvent(None, code, down)
            Quartz.CGEventSetFlags(event, flags)
            self._post(event)
        for m in mods:
            self._post(Quartz.CGEventCreateKeyboardEvent(None, _MOD_CODES[m], False))

    def scroll(self, x: float, y: float, dy: int, dx: int) -> None:
        at = Quartz.CGPointMake(x, y)
        self._post(Quartz.CGEventCreateMouseEvent(None, Quartz.kCGEventMouseMoved, at, 0))
        # Positive wheel values scroll up and left: "down" is negative.
        event = Quartz.CGEventCreateScrollWheelEvent2(
            None, Quartz.kCGScrollEventUnitLine, 2, -dy, -dx, 0
        )
        self._post(event)

    def release(self) -> None:
        for code in _MOD_CODES.values():
            with contextlib.suppress(Exception):
                self._post(Quartz.CGEventCreateKeyboardEvent(None, code, False))

    def listen_stop(self, on_stop: Callable[[], None]) -> "MacStopKey | None":
        try:
            return MacStopKey(on_stop)
        except OSError as exc:
            log.warning("desktop.stop_key_unavailable", extra={"why": str(exc)})
            return None


class MacStopKey:
    """Esc pressed anywhere: a session event tap that passes every key on unchanged. An active
    (not listen-only) tap needs Accessibility, which Enzo already has; a listen-only one would
    need Input Monitoring too. Keys Enzo sends itself are ignored (their sender is this
    process)."""

    def __init__(self, on_stop: Callable[[], None]) -> None:
        self._on_stop = on_stop
        self._tap: Any = None
        self._loop: Any = None
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, name="enzo-stop-key", daemon=True)
        self._thread.start()
        self._ready.wait(3)
        if self._tap is None:
            msg = "macOS refused the key watcher (Accessibility is off)"
            raise OSError(msg)

    def _run(self) -> None:
        mask = Quartz.CGEventMaskBit(Quartz.kCGEventKeyDown)
        self._tap = Quartz.CGEventTapCreate(
            Quartz.kCGSessionEventTap,
            Quartz.kCGHeadInsertEventTap,
            Quartz.kCGEventTapOptionDefault,
            mask,
            self._seen,
            None,
        )
        if self._tap is None:
            self._ready.set()
            return
        source = CF.CFMachPortCreateRunLoopSource(None, self._tap, 0)
        self._loop = CF.CFRunLoopGetCurrent()
        CF.CFRunLoopAddSource(self._loop, source, CF.kCFRunLoopCommonModes)
        Quartz.CGEventTapEnable(self._tap, True)
        self._ready.set()
        CF.CFRunLoopRun()

    def _seen(self, _proxy: Any, kind: int, event: Any, _refcon: Any) -> Any:
        if kind in (Quartz.kCGEventTapDisabledByTimeout, Quartz.kCGEventTapDisabledByUserInput):
            Quartz.CGEventTapEnable(self._tap, True)
            return event
        if kind == Quartz.kCGEventKeyDown:
            code = Quartz.CGEventGetIntegerValueField(event, Quartz.kCGKeyboardEventKeycode)
            sender = Quartz.CGEventGetIntegerValueField(event, Quartz.kCGEventSourceUnixProcessID)
            if code == _KEYCODES["escape"] and sender != os.getpid():
                self._on_stop()
        return event

    def close(self) -> None:
        if self._tap is not None:
            Quartz.CGEventTapEnable(self._tap, False)
        if self._loop is not None:
            CF.CFRunLoopStop(self._loop)
        self._thread.join(timeout=2)


def _node(
    got: dict[str, Any], el: Any, depth: int, path: str, focus: Any, default: Any
) -> Node | None:
    ax_role = str(got.get("AXRole") or "")
    if not ax_role:
        return None
    subrole = str(got.get("AXSubrole") or "")
    role = _SUBROLES.get(subrole) or _ROLES.get(ax_role, "container")
    position = _point(got.get("AXPosition"), AX.kAXValueCGPointType)
    size = _point(got.get("AXSize"), AX.kAXValueCGSizeType)
    rect = None
    if position is not None and size is not None and size.width > 0 and size.height > 0:
        rect = Rect(position.x, position.y, size.width, size.height)
    secure = subrole == "AXSecureTextField"
    raw = got.get("AXValue")
    name = ""
    for key in ("AXTitle", "AXDescription"):
        if isinstance(got.get(key), str) and got[key].strip():
            name = str(got[key])
            break
    if not name and (label := got.get("AXTitleUIElement")) is not None:
        name = str(_attr(label, "AXValue") or _attr(label, "AXTitle") or "")
    if not name and ax_role == "AXStaticText" and isinstance(raw, str):
        name, raw = raw, None
    if not name and isinstance(got.get("AXPlaceholderValue"), str):
        name = str(got["AXPlaceholderValue"])
    value = None
    if not secure and ax_role in _EDITABLE and isinstance(raw, str):
        value = raw
    elif ax_role in ("AXCheckBox", "AXRadioButton") and raw is not None:
        value = "on" if int(raw) else "off"
    elif secure:
        value = "•" if isinstance(raw, str) and raw else None
    enabled = got.get("AXEnabled")
    return Node(
        role=role,
        name=" ".join(name.split()),
        value=value,
        rect=rect,
        depth=depth,
        secure=secure,
        editable=ax_role in _EDITABLE or secure,
        multiline=ax_role == "AXTextArea",
        focused=focus is not None and bool(el == focus),
        enabled=True if enabled is None else bool(enabled),
        default=default is not None and bool(el == default),
        search=subrole == "AXSearchField",
        key=f"{path or '/'}:{role}",
        handle=el,
    )
