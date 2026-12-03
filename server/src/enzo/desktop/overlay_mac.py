"""The sign and ring on a Mac (#87): borderless panels on the status-bar level, on every Space,
that ignore the mouse and never become active, so clicks and keys go to the app beneath.

An accessory app (no Dock icon) on its own main thread; commands arrive on a reader thread and
run on the main one. AppKit places windows from the bottom left of the main screen; Enzo's
points start at its top left (the same space as accessibility positions), so y is flipped.
"""

import json
import threading
from typing import IO, Any

import AppKit  # type: ignore[import-not-found]
from PyObjCTools import AppHelper  # type: ignore[import-not-found]

#: The ring's width, and its gap to the element.
THICK, GAP = 3.0, 4.0
FONT_SIZE = 13.0


def _panel(frame: Any) -> Any:
    panel = AppKit.NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
        frame,
        AppKit.NSWindowStyleMaskBorderless | AppKit.NSWindowStyleMaskNonactivatingPanel,
        AppKit.NSBackingStoreBuffered,
        False,
    )
    panel.setLevel_(AppKit.NSStatusWindowLevel)
    panel.setOpaque_(False)
    panel.setBackgroundColor_(AppKit.NSColor.clearColor())
    panel.setIgnoresMouseEvents_(True)
    panel.setHasShadow_(False)
    panel.setHidesOnDeactivate_(False)
    panel.setSharingType_(AppKit.NSWindowSharingNone)  # kept out of screen captures, too
    panel.setCollectionBehavior_(
        AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
        | AppKit.NSWindowCollectionBehaviorStationary
        | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary
        | AppKit.NSWindowCollectionBehaviorIgnoresCycle
    )
    view = panel.contentView()
    view.setWantsLayer_(True)
    return panel


class Screen:
    def __init__(self) -> None:
        self.text: str | None = None
        self.rect: list[float] | None = None
        self.hidden = False
        zero = AppKit.NSMakeRect(0, 0, 10, 10)
        self.pill = _panel(zero)
        layer = self.pill.contentView().layer()
        layer.setBackgroundColor_(AppKit.NSColor.colorWithWhite_alpha_(0.1, 0.88).CGColor())
        self.label = AppKit.NSTextField.labelWithString_("")
        self.label.setFont_(AppKit.NSFont.systemFontOfSize_weight_(FONT_SIZE, 0.3))
        self.label.setTextColor_(AppKit.NSColor.whiteColor())
        self.pill.contentView().addSubview_(self.label)
        self.ring = _panel(zero)
        ring = self.ring.contentView().layer()
        ring.setBorderWidth_(THICK)
        ring.setBorderColor_(AppKit.NSColor.systemOrangeColor().CGColor())
        ring.setCornerRadius_(6.0)

    def apply(self, command: dict[str, Any]) -> None:
        self.text = command.get("sign", self.text)
        self.rect = command.get("ring", self.rect)
        self.hidden = command.get("hidden", self.hidden)
        main = AppKit.NSScreen.screens()[0].frame()  # the screen with the menu bar
        if self.text and not self.hidden:
            self.label.setStringValue_(self.text)
            self.label.sizeToFit()
            size = self.label.frame().size
            w, h = size.width + 28, size.height + 12
            visible = AppKit.NSScreen.mainScreen().visibleFrame()  # below the menu bar
            x = visible.origin.x + (visible.size.width - w) / 2
            y = visible.origin.y + visible.size.height - h - 8
            self.pill.setFrame_display_(AppKit.NSMakeRect(x, y, w, h), True)
            self.label.setFrameOrigin_(AppKit.NSMakePoint(14, 6))
            self.pill.contentView().layer().setCornerRadius_(h / 2)
            self.pill.orderFrontRegardless()
        else:
            self.pill.orderOut_(None)
        if self.rect and not self.hidden:
            x, y, w, h = self.rect
            pad = GAP + THICK
            frame = AppKit.NSMakeRect(
                x - pad, main.size.height - (y + h) - pad, w + 2 * pad, h + 2 * pad
            )
            self.ring.setFrame_display_(frame, True)
            self.ring.orderFrontRegardless()
        else:
            self.ring.orderOut_(None)
        AppKit.NSApp().updateWindows()


def run(commands: IO[bytes], answers: IO[bytes]) -> None:
    app = AppKit.NSApplication.sharedApplication()
    app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyAccessory)
    screen = Screen()
    done = threading.Event()

    def handle(line: bytes) -> None:
        screen.apply(json.loads(line))
        answers.write(b"ok\n")
        answers.flush()
        done.set()

    def read() -> None:
        for line in commands:
            done.clear()
            AppHelper.callAfter(handle, line)
            done.wait()  # one command at a time, in order
        AppHelper.callAfter(AppHelper.stopEventLoop)  # Enzo closed the pipe, or exited

    threading.Thread(target=read, name="enzo-overlay-input", daemon=True).start()
    # No Info.plist or nib: run the shared app directly rather than through NSApplicationMain.
    AppHelper.runEventLoop(installInterrupt=False, main=lambda _argv: app.run())
