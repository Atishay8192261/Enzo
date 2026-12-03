"""The sign and ring on an X11 desktop (#87): override-redirect windows (no window manager moves
or focuses them) whose input shape is empty, so every click goes to the app beneath."""

import json
import os
import select
from typing import IO, Any

from Xlib import X, display
from Xlib.ext import shape

PILL = (0x1F, 0x1F, 0x23)
TEXT = (0xFF, 0xFF, 0xFF)
RING = (0xFF, 0x9F, 0x0A)
#: The ring's width, and its gap to the element.
THICK, GAP = 3, 4
FONTS = ("-misc-fixed-bold-r-normal--18-*-*-*-*-*-iso10646-1", "fixed")


class Screen:
    def __init__(self) -> None:
        self.d = display.Display()
        screen = self.d.screen()
        self.root = screen.root
        self.width = int(screen.width_in_pixels)
        colors = screen.default_colormap
        pixel = {c: colors.alloc_color(*(v * 257 for v in c)).pixel for c in (PILL, TEXT, RING)}
        self.pill: Any = self._window(pixel[PILL])
        self.edges = [self._window(pixel[RING]) for _ in range(4)]
        name = next(f for f in FONTS if self.d.list_fonts(f, 1))
        # python-xlib's stubs miss 16-bit text: these are used as the library documents them.
        self.font: Any = self.d.open_font(name)
        self.gc = self.pill.create_gc(
            foreground=pixel[TEXT], background=pixel[PILL], font=self.font
        )
        self.text: str | None = None
        self.rect: list[float] | None = None
        self.hidden = False

    def _window(self, pixel: int) -> Any:
        w = self.root.create_window(
            0, 0, 1, 1, 0, X.CopyFromParent, X.InputOutput, X.CopyFromParent,
            background_pixel=pixel, override_redirect=True, event_mask=X.ExposureMask,
        )  # fmt: skip
        if self.d.has_extension("SHAPE"):
            w.shape_rectangles(shape.SO.Set, shape.SK.Input, X.Unsorted, 0, 0, [])
        w.set_wm_name("Enzo")
        return w

    def apply(self, command: dict[str, Any]) -> None:
        self.text = command.get("sign", self.text)
        self.rect = command.get("ring", self.rect)
        self.hidden = command.get("hidden", self.hidden)
        if self.text and not self.hidden:
            ext = self.font.query_text_extents(_chars(self.text))
            h = ext.font_ascent + ext.font_descent + 12
            w = ext.overall_width + 28
            self.pill.configure(
                x=(self.width - w) // 2, y=10, width=w, height=h, stack_mode=X.Above
            )
            self.pill.map()
            self.draw()
        else:
            self.pill.unmap()
        if self.rect and not self.hidden:
            x, y, w, h = (round(v) for v in self.rect)
            x0, y0 = x - GAP - THICK, y - GAP - THICK
            ww, hh = w + 2 * (GAP + THICK), h + 2 * (GAP + THICK)
            sides = [
                (x0, y0, ww, THICK),
                (x0, y0 + hh - THICK, ww, THICK),
                (x0, y0, THICK, hh),
                (x0 + ww - THICK, y0, THICK, hh),
            ]
            for edge, (ex, ey, ew, eh) in zip(self.edges, sides, strict=True):
                edge.configure(x=ex, y=ey, width=ew, height=eh, stack_mode=X.Above)
                edge.map()
        else:
            for edge in self.edges:
                edge.unmap()
        self.d.sync()

    def draw(self) -> None:
        if self.text:
            chars = _chars(self.text)
            ascent = self.font.query_text_extents(chars).font_ascent
            self.pill.image_text_16(self.gc, 14, 6 + ascent, chars)
            self.d.flush()


def _chars(text: str) -> list[int]:
    """The text as X's 16-bit characters (a character past them shows as "?")."""
    return [ord(c) if ord(c) <= 0xFFFF else ord("?") for c in text]


def run(commands: IO[bytes], answers: IO[bytes]) -> None:
    screen = Screen()
    fd, xfd = commands.fileno(), screen.d.fileno()
    buffered = b""
    try:
        while True:
            ready, _, _ = select.select([fd, xfd], [], [])
            while screen.d.pending_events():
                if screen.d.next_event().type == X.Expose:
                    screen.draw()
            if fd not in ready:
                continue
            chunk = os.read(fd, 4096)
            if not chunk:
                return  # Enzo closed the pipe, or exited
            buffered += chunk
            while b"\n" in buffered:
                line, buffered = buffered.split(b"\n", 1)
                screen.apply(json.loads(line))
                answers.write(b"ok\n")
                answers.flush()
    finally:
        screen.d.close()
