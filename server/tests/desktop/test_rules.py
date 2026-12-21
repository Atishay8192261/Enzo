"""Which desktop steps ask first, what is never done, and what the brain sees (ADR 0035)."""

import io

import pytest
from PIL import Image

from enzo.brain.config import VisionConfig
from enzo.desktop.base import (
    App,
    Capture,
    Combo,
    DesktopError,
    Node,
    Rect,
    Tree,
    Window,
    parse_combo,
    same_app,
)
from enzo.desktop.rules import (
    blocked_key,
    click_risk,
    field_lines,
    key_risk,
    refused,
    target_at,
    type_risk,
)
from enzo.desktop.session import DesktopTask, Shot, masked_shot, render, shot_size

FIELD = Node("text field", "Message", rect=Rect(0, 0, 10, 10), editable=True)
SEARCH = Node("text field", "Search", rect=Rect(0, 0, 10, 10), editable=True, search=True)
SECRET = Node("password field", "Password", rect=Rect(0, 0, 10, 10), secure=True)
LIST = Node("row", "Invoice.pdf", rect=Rect(0, 0, 10, 10))


@pytest.mark.parametrize(
    ("text", "mods", "key"),
    [
        ("enter", set(), "enter"),
        ("Return", set(), "enter"),
        ("cmd+s", {"cmd"}, "s"),
        ("Command+Shift+T", {"cmd", "shift"}, "t"),
        ("ctrl+alt+Delete", {"ctrl", "alt"}, "delete"),
        ("option+plus", {"alt"}, "+"),
        ("esc", set(), "escape"),
        ("PageDown", set(), "pagedown"),
    ],
)
def test_keys_read_as_people_write_them(text: str, mods: set[str], key: str) -> None:
    assert parse_combo(text) == Combo(frozenset(mods), key)


@pytest.mark.parametrize("text", ["", "cmd+", "hyper+s", "ctrl+banana", "+s"])
def test_keys_enzo_cannot_press_are_refused_in_plain_words(text: str) -> None:
    with pytest.raises(DesktopError):
        parse_combo(text)


def test_enter_asks_in_any_field_but_a_search_box() -> None:
    enter = parse_combo("enter")
    assert key_risk(enter, FIELD, None) == "it may send or submit what is in “Message”"
    multi = Node("text area", "Reply", editable=True, multiline=True)  # a chat box
    assert key_risk(enter, multi, None) == "it may send or submit what is in “Reply”"
    assert key_risk(enter, SEARCH, None) is None
    assert key_risk(enter, SECRET, None) == "it submits a password"
    assert key_risk(parse_combo("cmd+enter"), SEARCH, None) == "it may send what was typed"
    # Unknown focus: Enzo cannot tell, so it asks.
    assert key_risk(enter, None, None) == "it may send or submit something"


def test_enter_presses_the_focused_button_or_the_windows_default_one() -> None:
    enter = parse_combo("enter")
    send = Node("button", "Send now", default=True)
    assert key_risk(enter, send, None) == "it sends or posts something"
    assert key_risk(enter, LIST, send) == "it presses “Send now”, which sends or posts something"
    assert key_risk(enter, LIST, Node("button", "Open", default=True)) is None


def test_delete_asks_outside_a_text_field() -> None:
    assert key_risk(parse_combo("backspace"), FIELD, None) is None
    assert key_risk(parse_combo("delete"), LIST, None) == "it deletes what is selected"
    assert key_risk(parse_combo("cmd+backspace"), LIST, None) == "it deletes what is selected"
    assert key_risk(parse_combo("cmd+shift+backspace"), LIST, None) == "it may empty the trash"
    assert key_risk(parse_combo("cmd+shift+d"), FIELD, None) == "it sends a message"
    assert key_risk(parse_combo("tab"), FIELD, None) is None
    assert key_risk(parse_combo("cmd+s"), FIELD, None) is None


def test_shortcuts_for_the_whole_computer_are_never_pressed() -> None:
    for keys in ("cmd+space", "cmd+tab", "alt+tab", "alt+f2", "ctrl+alt+t", "cmd+alt+esc"):
        assert blocked_key(parse_combo(keys), "cmd") is not None, keys
    assert blocked_key(parse_combo("super+e"), "ctrl") is not None  # Linux: Super is the desktop's
    assert blocked_key(parse_combo("cmd+s"), "cmd") is None
    assert blocked_key(parse_combo("ctrl+s"), "ctrl") is None


def test_a_click_asks_when_the_label_or_the_brains_words_say_it_sends_buys_or_deletes() -> None:
    assert click_risk(Node("button", "Send"), "the button") == "it sends or posts something"
    assert click_risk(Node("button", ""), "Delete button") == "it deletes or cancels something"
    assert click_risk(Node("button", "Place order"), "") == "it buys or pays for something"
    assert click_risk(Node("button", "Bold"), "bold") is None
    assert click_risk(None, "Post it") == "it sends or posts something"


def test_typing_a_password_card_or_code_asks() -> None:
    assert type_risk(SECRET, "x") == "it enters a password"
    card = Node("text field", "Card number", editable=True)
    assert type_risk(card, "4") == "it enters payment card details"
    assert type_risk(FIELD, "4242 4242 4242 4242") == "it enters payment card details"
    code = Node("text field", "Verification code", editable=True)
    assert type_risk(code, "123456") == "it enters a one-time code"
    assert type_risk(FIELD, "lunch at noon") is None


def test_terminals_browsers_settings_and_password_managers_are_never_driven() -> None:
    assert refused("Terminal") is not None
    assert refused("iTerm") is not None
    assert refused("x", App("iTerm2", 1, "com.googlecode.iterm2")) is not None
    assert refused("Safari") is not None
    assert refused("Google Chrome") is not None
    assert refused("System Settings") is not None
    assert refused("1Password") is not None
    for name in (
        "Visual Studio Code",
        "Cursor",
        "Script Editor",
        "Shortcuts",
        "Firefox Developer Edition",
        "Tor Browser",
        "Bitwarden",
        "LastPass",
        "Authy Desktop",
        "GNOME Console",
    ):
        assert refused(name) is not None, name
    assert refused("x", App("Arc", 3, "company.thebrowser.Browser")) is not None
    assert refused("x", App("Code", 4, "com.microsoft.VSCode")) is not None
    assert refused("Notes") is None
    assert refused("Pages") is None
    assert refused("Calendar") is None
    assert refused("Mail", App("Mail", 2, "com.apple.mail")) is None


def test_app_names_match_however_the_user_writes_them() -> None:
    mail = App("Mail", 1, "com.apple.mail")
    assert same_app("mail", mail)
    assert same_app("Mail.app", mail)
    assert same_app("com.apple.mail", mail)
    assert not same_app("Mailbox", mail)
    assert not same_app("", mail)


def test_the_card_shows_what_the_window_holds_with_secrets_masked() -> None:
    nodes = [
        Node("text field", "To", value="bob@example.com", editable=True),
        Node("password field", "Password", value="•", secure=True),
        Node("text field", "Card number", value="4242424242424242", editable=True),
        Node("button", "Send"),
    ]
    assert field_lines(nodes) == [
        "  To: bob@example.com",
        "  Password: filled (hidden)",
        "  Card number: card number ending 4242",
    ]


def test_the_element_under_a_point_is_the_smallest_that_does_something() -> None:
    window = Node("window", "W", rect=Rect(0, 0, 100, 100))
    group = Node("container", "Box", rect=Rect(0, 0, 50, 50))
    button = Node("button", "Send", rect=Rect(10, 10, 20, 10))
    assert target_at([window, group, button], 15, 15) is button
    assert target_at([window, group, button], 40, 40) is group
    assert target_at([window, group, button], 200, 200) is None


def test_the_window_reads_as_indented_lines_with_refs_and_no_secret() -> None:
    task = DesktopTask(conversation=__import__("uuid").uuid4(), task="t", apps=["Postbox"])
    app = App("Postbox", 1)
    nodes = (
        Node("window", "New message", rect=Rect(0, 0, 9, 9), depth=0, key="/:window"),
        Node("container", "", rect=Rect(0, 0, 9, 9), depth=1, key="/0:container"),
        Node("text field", "To", value="bob", rect=Rect(1, 1, 1, 1), depth=2, key="/0/0:t"),
        Node("container", "Card", rect=Rect(0, 0, 9, 9), depth=2, key="/0/1:container"),
        Node(
            "text field",
            "Card",
            value="4242 4242 4242 4242",
            rect=Rect(1, 2, 1, 1),
            depth=3,
            editable=True,
            key="/0/1/0:t",
        ),
        Node(
            "password field",
            "PIN",
            value="•",
            rect=Rect(1, 3, 1, 1),
            depth=3,
            secure=True,
            focused=True,
            key="/0/1/1:p",
        ),
        Node("button", "Send", rect=Rect(1, 4, 1, 1), depth=1, enabled=False, key="/1:b"),
    )
    text, refs = render(Tree(app, "New message", nodes), task)
    assert text == (
        '- text field "To" [ref=c1]: bob\n'
        '- container "Card" [ref=c2]\n'
        '  - text field "Card" [ref=c3]: •••• 4242\n'
        '  - password field "PIN" [ref=c4] (focused): filled (hidden)\n'
        '- button "Send" [ref=c5] (disabled)'
    )
    assert refs["c5"] is nodes[-1]
    # The same element keeps its ref when the window is read again.
    again, _ = render(Tree(app, "New message", nodes[2:3]), task)
    assert again == '- text field "To" [ref=c1]: bob'


def test_a_screenshot_is_sized_once_for_every_brain() -> None:
    grok = VisionConfig(max_edge=1568, patch=28, max_patches=1568, source="t")
    assert shot_size(3024, 1964, []) == (1280, 831)
    w, h = shot_size(3024, 1964, [grok])
    assert w <= 1280
    assert (w // 28 + 1) * (h // 28 + 1) <= 1568
    assert shot_size(800, 600, []) == (800, 600)


def test_a_point_on_the_screenshot_maps_to_the_screen() -> None:
    shot = Shot(1280, 800, Rect(0, 0, 1440, 900))
    assert shot.to_screen(640, 400) == (720, 450)
    with pytest.raises(DesktopError):
        shot.to_screen(1280, 10)


def test_other_apps_and_password_fields_are_black_on_a_screenshot() -> None:
    image = Image.new("RGB", (200, 100), (10, 200, 10))
    out = io.BytesIO()
    image.save(out, format="PNG")
    capture = Capture(out.getvalue(), 200, 100, Rect(0, 0, 100, 50))  # 2 pixels per point
    windows = [  # front to back, as the system lists them
        Window(-1, Rect(0, 0, 100, 5), system=True),  # the menu bar, in front of all
        Window(7, Rect(60, 0, 40, 50)),  # another app, in front
        Window(1, Rect(0, 0, 80, 50)),  # the task's app, partly behind it
    ]
    png, w, h = masked_shot(capture, windows, {1}, [Rect(10, 20, 10, 10)], [])
    shot = Image.open(io.BytesIO(png)).convert("RGB")
    assert (w, h) == (200, 100)
    assert shot.getpixel((20, 60)) == (10, 200, 10)  # the task's app
    assert shot.getpixel((30, 50)) == (0, 0, 0)  # its password field
    assert shot.getpixel((150, 60)) == (0, 0, 0)  # the other app in front of it
    assert shot.getpixel((150, 4)) == (10, 200, 10)  # the menu bar, above everything
