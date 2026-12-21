"""Where a click lands on a Mac (#86), without a Mac: the window list as macOS gives it, the
accessibility positions of elements, and how a point on a screenshot maps to the screen."""

import io
from typing import Any

import pytest
from PIL import Image

from enzo.desktop.base import Capture, Rect, Window, window_at
from enzo.desktop.mac_windows import window_of
from enzo.desktop.session import Shot, masked_shot, shot_size

NOTES, MESSAGES, DOCK = 811, 922, 612
REGULAR = {NOTES, MESSAGES}
#: The main display, as ``Backend.screen`` gives it.
SCREEN = Rect(0, 0, 1512, 982)


def info(
    owner: str, pid: int, layer: int, x: float, y: float, w: float, h: float, **more: Any
) -> dict[str, Any]:
    """One entry as ``CGWindowListCopyWindowInfo`` returns it (bounds in points)."""
    return {
        "kCGWindowAlpha": 1,
        "kCGWindowBounds": {"Height": h, "Width": w, "X": x, "Y": y},
        "kCGWindowIsOnscreen": 1,
        "kCGWindowLayer": layer,
        "kCGWindowMemoryUsage": 2176,
        "kCGWindowNumber": 40 + pid % 50,
        "kCGWindowOwnerName": owner,
        "kCGWindowOwnerPID": pid,
        "kCGWindowSharingState": 1,
        "kCGWindowStoreType": 1,
        **more,
    }


#: A 14" MacBook Pro (1512x982 points, 3024x1964 pixels) with a second display on its left,
#: front to back as macOS lists them.
WINDOW_LIST = [
    info("Window Server", 160, 25, 1452, 0, 24, 37, kCGWindowName="StatusIndicator"),
    info("Window Server", 160, 24, 0, 0, 1512, 37, kCGWindowName="Menubar"),
    info("Control Center", 640, 25, 1380, 0, 70, 37),
    info("NotificationCenter", 655, 23, 1150, 45, 352, 90),  # a banner
    info("Dock", DOCK, 20, 0, 0, 1512, 982, kCGWindowName="Dock"),  # the whole screen
    info("Notes", NOTES, 101, 300, 90, 220, 180),  # a pop-up menu
    info("Notes", NOTES, 0, 460, 180, 600, 300),  # a sheet
    info("Notes", NOTES, 0, 200, 80, 1100, 760, kCGWindowName="Notes"),
    info("Open and Save Panel Service", 700, 0, 500, 200, 500, 400, kCGWindowAlpha=0),
    info("Notes", NOTES, 0, 200, 840, 1100, 1),  # a line, not a window
    info("Messages", MESSAGES, 0, -1800, 120, 900, 700, kCGWindowName="Mum"),
]


def windows() -> list[Window]:
    return [w for i in WINDOW_LIST if (w := window_of(i, REGULAR.__contains__)) is not None]


def test_the_window_list_marks_the_systems_overlays() -> None:
    found = windows()
    kinds = [(w.owner, w.system, w.helper, w.overlay) for w in found]
    assert kinds == [
        ("Window Server", False, False, True),
        ("Window Server", True, False, False),  # the menu bar
        ("Control Center", False, False, True),
        ("NotificationCenter", False, False, True),
        ("Dock", False, False, True),
        ("Notes", False, False, False),
        ("Notes", False, False, False),
        ("Notes", False, False, False),
        ("Messages", False, False, False),  # the transparent panel and the line are gone
    ]
    assert found[4].rect == Rect(0, 0, 1512, 982)
    assert found[-1].rect == Rect(-1800, 120, 900, 700)
    helper = window_of(info("Open and Save Panel Service", 700, 0, 1, 2, 3, 4), lambda _p: False)
    assert helper is not None
    assert (helper.helper, helper.overlay) == (True, False)


def ax_center(x: float, y: float, w: float, h: float) -> tuple[float, float]:
    """An element's AXPosition + AXSize (global points, top left) as Enzo clicks it."""
    return Rect(x, y, w, h).center


@pytest.mark.parametrize(
    ("element", "owner", "rect"),
    [
        (ax_center(900, 95, 28, 28), "Notes", Rect(200, 80, 1100, 760)),  # New Note, toolbar
        (ax_center(240, 300, 200, 40), "Notes", Rect(200, 80, 1100, 760)),  # a note in the list
        (ax_center(700, 420, 80, 30), "Notes", Rect(460, 180, 600, 300)),  # the sheet's button
        (ax_center(310, 100, 200, 22), "Notes", Rect(300, 90, 220, 180)),  # a menu item
        (ax_center(1100, 90, 40, 30), "Notes", Rect(200, 80, 1100, 760)),  # beside the banner
        (ax_center(1200, 90, 80, 30), "NotificationCenter", Rect(1150, 45, 352, 90)),  # banner
        (ax_center(60, 5, 40, 22), "Window Server", Rect(0, 0, 1512, 37)),  # the File menu
        (ax_center(-1500, 400, 300, 40), "Messages", Rect(-1800, 120, 900, 700)),  # display 2
    ],
)
def test_a_click_on_an_element_lands_in_the_window_that_holds_it(
    element: tuple[float, float], owner: str, rect: Rect
) -> None:
    found = window_at(windows(), *element, SCREEN)
    assert found is not None
    assert (found.owner, found.rect) == (owner, rect)


def test_a_point_with_no_app_window_has_none() -> None:
    assert window_at(windows(), 1400, 900, SCREEN) is None  # only the Dock's layer is there
    assert window_at(windows(), -100, 400, SCREEN) is None  # between the windows of display 2


def test_only_a_layer_as_big_as_a_display_or_enzos_own_sign_lets_a_click_through() -> None:
    dock_on_display_2 = Window(DOCK, Rect(-1800, 0, 1800, 1169), overlay=True, owner="Dock")
    sign = Window(5150, Rect(1150, 45, 352, 90), overlay=True, owner="Python")
    behind = [dock_on_display_2, sign, *windows()]
    found = window_at(behind, -1500, 400, SCREEN)
    assert found is not None
    assert found.owner == "Messages"
    found = window_at(behind, 1240, 105, SCREEN, ours={5150})
    assert found is not None
    assert found.owner == "NotificationCenter"  # the sign passes; the banner beneath does not
    found = window_at([sign, *windows()[5:]], 1240, 105, SCREEN, ours={5150})
    assert found is not None
    assert found.owner == "Notes"


@pytest.mark.parametrize(
    ("pixels", "screen", "sent"),
    [
        ((3024, 1964), Rect(0, 0, 1512, 982), (1280, 831)),  # Retina, 2 pixels per point
        ((1920, 1080), Rect(0, 0, 1920, 1080), (1280, 720)),  # 1 pixel per point
        ((2880, 1800), Rect(0, 0, 1440, 900), (1280, 800)),  # Retina at "more space"
        ((1280, 800), Rect(0, 0, 1280, 800), (1280, 800)),  # already small: not scaled
        ((1920, 1080), Rect(-1920, 0, 1920, 1080), (1280, 720)),  # a display left of the main
    ],
)
def test_a_point_on_the_screenshot_is_the_same_point_on_the_screen(
    pixels: tuple[int, int], screen: Rect, sent: tuple[int, int]
) -> None:
    assert shot_size(*pixels, []) == sent
    shot = Shot(*sent, screen)
    assert shot.to_screen(0, 0) == (screen.x, screen.y)
    # An element's center, as the brain finds it on the image, clicks within half a point of it.
    for px, py in [(screen.x + 37.5, screen.y + 12.25), screen.center]:
        ix = (px - screen.x) * sent[0] / screen.w
        iy = (py - screen.y) * sent[1] / screen.h
        x, y = shot.to_screen(ix, iy)
        assert abs(x - px) < 1e-6
        assert abs(y - py) < 1e-6
        x, y = shot.to_screen(round(ix), round(iy))  # whole pixels, as a brain gives them
        assert abs(x - px) <= 0.5 * screen.w / sent[0] + 1e-6
        assert abs(y - py) <= 0.5 * screen.h / sent[1] + 1e-6


def test_a_retina_screenshot_shows_the_tasks_app_through_the_docks_layer() -> None:
    image = Image.new("RGB", (3024, 1964), (10, 200, 10))
    out = io.BytesIO()
    image.save(out, format="PNG")
    capture = Capture(out.getvalue(), 3024, 1964, Rect(0, 0, 1512, 982))
    png, w, h = masked_shot(capture, windows(), {NOTES}, [], [])
    shot = Image.open(io.BytesIO(png)).convert("RGB")
    assert (w, h) == (1280, 831)
    k = 1280 / 1512

    def at(x: float, y: float) -> object:
        return shot.getpixel((round(x * k), round(y * k)))

    assert at(914, 109) == (10, 200, 10)  # Notes, behind the Dock's layer
    assert at(700, 10) == (10, 200, 10)  # the menu bar
    assert at(1300, 100) == (0, 0, 0)  # a notification banner over Notes
    assert at(1400, 900) == (0, 0, 0)  # no window of the task's apps


def test_only_an_overlay_over_the_whole_screen_counts_as_see_through() -> None:
    screen = Rect(0, 0, 1512, 982)
    assert Rect(0, 0, 1512, 982).covers(screen)
    assert Rect(-10, -10, 1600, 1000).covers(screen)
    for short in (Rect(0, 0, 1512, 981), Rect(0, 0, 1511, 982), Rect(1, 0, 1512, 982)):
        assert not short.covers(screen)
    assert not Rect(0, 1, 1512, 982).covers(screen)
