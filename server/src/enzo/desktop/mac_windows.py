"""macOS's window list, read without PyObjC so it is tested on any system (ADR 0035, #86).

``CGWindowListCopyWindowInfo`` lists every window on screen front to back, the system's own
included: the Dock keeps a window over the whole screen (layer 20) in front of every app, and
Notification Center and Control Center have theirs. They belong to no app Enzo works in, so they
are overlays: clicks pass through them to the app's window beneath.

Bounds (``kCGWindowBounds``) are global points with the origin at the top left of the main
display, the same space as accessibility positions (``AXPosition``) and Quartz mouse events.
"""

from collections.abc import Callable, Mapping
from typing import Any

from enzo.desktop.base import Rect, Window

#: Quartz's ``kCGMainMenuWindowLevel`` (PyObjC 13.1 metadata): the menu bar's layer.
MAIN_MENU_LEVEL = 24
#: Windows of these system services show a dialog for the app in front (a sandboxed app's
#: Save panel): they count as that app's.
HELPERS = {"Open and Save Panel Service", "com.apple.appkit.xpc.openAndSavePanelService"}


def window_of(info: Mapping[str, Any], regular: Callable[[int], bool]) -> Window | None:
    """One entry of the window list; None when it shows nothing (transparent, or a line).
    ``regular`` says whether a pid is an app in the Dock (the apps Enzo can work in)."""
    if float(info.get("kCGWindowAlpha", 1.0)) <= 0:
        return None
    b = info.get("kCGWindowBounds") or {}
    rect = Rect(
        float(b.get("X", 0)),
        float(b.get("Y", 0)),
        float(b.get("Width", 0)),
        float(b.get("Height", 0)),
    )
    if rect.w <= 1 or rect.h <= 1:
        return None
    owner = str(info.get("kCGWindowOwnerName") or "")
    pid = int(info.get("kCGWindowOwnerPID", 0))
    system = owner == "Window Server" and int(info.get("kCGWindowLayer", 0)) == MAIN_MENU_LEVEL
    helper = owner in HELPERS
    return Window(
        pid=pid,
        rect=rect,
        title=str(info.get("kCGWindowName") or ""),
        system=system,
        helper=helper,
        overlay=not (system or helper or regular(pid)),
        owner=owner,
    )
