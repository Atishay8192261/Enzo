"""Which desktop steps need their own yes (ADR 0035), with the browser's rules (ADR 0027).

A desktop task is approved once. Steps then run on their own, except anything irreversible or
outward (spec §12.3): a click or key that sends, posts, buys, pays or deletes, entering a
password, card or one-time code, and going into an app the user did not approve. The words come
from the app's own labels (its accessibility tree) and from how the brain names the target:
either one saying "Send" is enough to ask.
"""

from collections.abc import Iterable, Sequence

from enzo.browser.rules import Field, SecretKind, looks_like_card, masked, secret_kind, verb_risk
from enzo.desktop.base import App, Combo, Node, app_key

#: Roles a click presses (its label says what it does).
PRESSABLE = {
    "button",
    "toggle button",
    "menu item",
    "link",
    "checkbox",
    "radio button",
    "tab",
    "pop-up button",
    "list item",
    "cell",
    "image",
}

#: Apps Enzo never drives, whatever the user approves: each could get around the approvals.
#: A terminal runs commands and shows Enzo's own cards; so does a code editor's built-in terminal,
#: and a script app runs code; a browser shows Enzo's web app (websites go through the browser
#: steps); System Settings changes Enzo's own permissions; password managers and authenticator
#: apps hold secrets.
REFUSED: dict[str, str] = {
    **dict.fromkeys(
        (
            "terminal",
            "iterm",
            "iterm2",
            "ghostty",
            "alacritty",
            "kitty",
            "wezterm",
            "warp",
            "hyper",
            "tabby",
            "gnometerminal",
            "konsole",
            "xterm",
            "uxterm",
            "xfce4terminal",
            "terminator",
            "tilix",
            "rxvt",
            "urxvt",
            "foot",
            "rio",
            "wave",
            "gnomeconsole",
            "kgx",
            "ptyxis",
            "blackbox",
            "guake",
            "tilda",
            "yakuake",
            "lxterminal",
            "mateterminal",
            "qterminal",
            "contour",
            "cooltretroterm",
        ),
        "it is a terminal: it could run commands or answer Enzo's own approvals",
    ),
    **dict.fromkeys(
        (
            # Code editors with a terminal of their own, and apps that run scripts.
            "code",
            "visualstudiocode",
            "vscodium",
            "codium",
            "cursor",
            "windsurf",
            "zed",
            "xcode",
            "pycharm",
            "intellijidea",
            "webstorm",
            "goland",
            "clion",
            "rider",
            "rubymine",
            "phpstorm",
            "fleet",
            "emacs",
            "macvim",
            "gvim",
            "neovide",
            "scripteditor",
            "automator",
            "shortcuts",
        ),
        "it can run commands (a built-in terminal or scripts), which would skip Enzo's approvals",
    ),
    **dict.fromkeys(
        (
            "googlechrome",
            "chrome",
            "chromium",
            "safari",
            "firefox",
            "microsoftedge",
            "edge",
            "arc",
            "brave",
            "bravebrowser",
            "opera",
            "vivaldi",
            "orion",
            "zenbrowser",
            "browser",  # Arc's app id ends in .Browser
            "googlechromecanary",
            "chromecanary",
            "googlechromebeta",
            "googlechromedev",
            "microsoftedgebeta",
            "microsoftedgedev",
            "microsoftedgecanary",
            "firefoxdeveloperedition",
            "firefoxnightly",
            "librewolf",
            "waterfox",
            "floorp",
            "torbrowser",
            "mullvadbrowser",
            "duckduckgo",
            "sigmaos",
            "thorium",
            "epiphany",
            "falkon",
            "qutebrowser",
            "midori",
            "yandex",
        ),
        "it is a web browser: Enzo uses websites through its own browser, and a browser could "
        "show Enzo's web app",
    ),
    **dict.fromkeys(
        (
            "systemsettings",
            "systempreferences",
            "gnomecontrolcenter",
            "systemsettings5",
            "kdesystemsettings",
            "xfce4settingsmanager",
            "cinnamonsettings",
            "budgiecontrolcenter",
            "unitycontrolcenter",
        ),
        "it holds the computer's settings, including what Enzo is allowed to do",
    ),
    **dict.fromkeys(
        (
            "keychainaccess",
            "passwords",
            "1password",
            "1password7",
            "bitwarden",
            "keepassxc",
            "keepass",
            "keepassx",
            "seahorse",
            "passwordsandkeys",
            "kwalletmanager",
            "kwalletmanager5",
            "lastpass",
            "dashlane",
            "keeper",
            "keeperpasswordmanager",
            "protonpass",
            "enpass",
            "nordpass",
            "strongbox",
            "roboform",
            "authy",
            "authydesktop",
            "enteauth",
            "yubicoauthenticator",
        ),
        "it holds passwords or sign-in codes",
    ),
    "enzo": "it is Enzo itself",
}


def refused(name: str, app: App | None = None) -> str | None:
    """Why Enzo never drives this app, or None."""
    names = [name] if app is None else [name, app.name, app.bundle or ""]
    for n in names:
        keys = {app_key(n), app_key(n.rsplit(".", 1)[-1])}
        for key in keys:
            if key in REFUSED:
                return REFUSED[key]
    return None


def field_of(node: Node) -> Field:
    """An element as the browser's secret rules read a form field."""
    return Field(tag="input", type="password" if node.secure else "", label=node.name)


def secret_of(node: Node | None) -> SecretKind | None:
    """A password, payment card or one-time code field, from the app's own words."""
    if node is None or not (node.editable or node.secure):
        return None
    return secret_kind(field_of(node))


def click_risk(node: Node | None, said: str) -> str | None:
    """Why this click asks first, or None: the element's label, or the brain's words for it."""
    for words in (node.name if node else "", said):
        if words and (why := verb_risk(words)):
            return f"it {why}"
    return None


def hidden_risk(nodes: Sequence[Node], x: float, y: float) -> str | None:
    """Why a click here asks first whatever is on top: a page in the app can draw a menu of its
    own over a button, and the element tree does not say which of the two is seen."""
    under = (n for n in nodes if n.rect is not None and n.rect.contains(x, y))
    pressed = (n for n in under if n.role in ("button", "menu button", "menu item"))
    return next((why for n in pressed if (why := click_risk(n, ""))), None)


def covered_by(nodes: Sequence[Node], node: Node, x: float, y: float) -> Node | None:
    """The item of an open menu that a click on ``node`` at this point would press instead."""
    top = target_at(nodes, x, y)
    return top if top and top.role == "menu item" and top.key != node.key else None


def menu_items(nodes: Sequence[Node]) -> list[str]:
    """What the open menus offer. Part of what a key or typed text is checked against: every step
    of a reply is checked before the first one runs, and that one may open a menu."""
    return [n.name for n in nodes if n.role == "menu item"]


def menu_key_risk(combo: Combo, nodes: Sequence[Node]) -> str | None:
    """Enter and Space press the marked item of an open menu, and an app does not always say
    which one is marked: they ask when one of the items would."""
    if combo.key not in ("enter", "space"):
        return None
    items = (n for n in nodes if n.role == "menu item")
    return next((why for n in items if (why := click_risk(n, ""))), None)


def type_risk(node: Node | None, text: str) -> str | None:
    """Why typing this text here asks first, or None."""
    kind = secret_of(node)
    if kind == "password":
        return "it enters a password"
    if kind == "card" or looks_like_card(text):
        return "it enters payment card details"
    if kind == "code":
        return "it enters a one-time code"
    return None


#: Shortcuts that send or delete in common apps (Mail's Send is Cmd+Shift+D).
_SHORTCUTS: dict[tuple[frozenset[str], str], str] = {
    (frozenset({"cmd", "shift"}), "d"): "it sends a message",
    (frozenset({"cmd", "shift"}), "backspace"): "it may empty the trash",
    (frozenset({"cmd", "alt", "shift"}), "backspace"): "it may empty the trash",
}


def key_risk(combo: Combo, focus: Node | None, default: Node | None) -> str | None:
    """Why pressing this key asks first, or None.

    Enter in a text field can send what it holds (a chat box sends on Enter, even a multi-line
    one), so it asks unless the field is a search box; Enter on a button presses it; Enter also
    presses the window's default button. Delete outside a text field deletes what is selected
    (a file, an email).
    When Enzo cannot tell what has the keyboard, Enter and Delete ask.
    """
    if why := _SHORTCUTS.get((combo.mods, combo.key)):
        return why
    if combo.key == "enter":
        return _enter_risk(combo, focus, default)
    if combo.key in ("backspace", "delete"):
        if focus is None:
            return "it may delete what is selected"
        if not (focus.editable or focus.secure):
            return "it deletes what is selected"
    return None


def _enter_risk(combo: Combo, focus: Node | None, default: Node | None) -> str | None:  # noqa: PLR0911
    if focus is None:
        return "it may send or submit something"
    if focus.secure:
        return "it submits a password"
    if combo.mods & {"cmd", "ctrl"}:
        return "it may send what was typed"
    # A chat app's message box is a multi-line field that sends on Enter: every field asks
    # but a search box. New lines in typed text are line breaks (Shift+Enter), not this.
    if focus.editable and not focus.search:
        return f"it may send or submit what is in “{focus.name or 'the field'}”"
    if focus.role in PRESSABLE and (why := click_risk(focus, "")):
        return why
    if default is not None and (why := verb_risk(default.name)):
        return f"it presses “{default.name}”, which {why}"
    return None


#: System-wide shortcuts: each reaches past the app in front (a launcher that opens any app, a
#: run box, switching apps behind the task's back), so Enzo never presses them.
_SYSTEM_KEYS: tuple[tuple[frozenset[str], str], ...] = (
    (frozenset({"cmd"}), "space"),
    (frozenset({"cmd"}), "tab"),
    (frozenset({"cmd", "shift"}), "tab"),
    (frozenset({"cmd", "alt"}), "escape"),
    (frozenset({"cmd", "alt"}), "space"),
    (frozenset({"ctrl", "cmd"}), "q"),
    (frozenset({"ctrl"}), "space"),
    (frozenset({"alt"}), "tab"),
    (frozenset({"alt", "shift"}), "tab"),
    (frozenset({"alt"}), "f2"),
    (frozenset({"ctrl", "alt"}), "t"),
    (frozenset({"ctrl", "alt"}), "delete"),
    (frozenset({"ctrl", "alt"}), "backspace"),
    (frozenset({"ctrl", "alt"}), "l"),
)


def blocked_key(combo: Combo, primary: str) -> str | None:
    """Why Enzo never presses this key, or None. On Linux the Super key belongs to the desktop
    (its launcher and window shortcuts), so no combination with it is pressed."""
    if (combo.mods, combo.key) in _SYSTEM_KEYS:
        return "it is a shortcut for the whole computer, not for the app"
    if primary != "cmd" and "cmd" in combo.mods:
        return "the Super key belongs to the desktop, not to the app"
    return None


def field_lines(nodes: Iterable[Node]) -> list[str]:
    """What the window's fields hold, for an approval card: secrets masked (§12.3, §12.5)."""
    lines = []
    for n in nodes:
        if not (n.editable or n.secure):
            continue
        name = " ".join((n.name or n.role).split())[:60]
        kind = secret_of(n)
        if n.secure:
            value = "filled (hidden)" if n.value else "(hidden)"
        elif kind is not None:
            value = masked(kind, n.value or "")
        else:
            value = " ".join((n.value or "").split())[:120] or "empty"
        lines.append(f"  {name}: {value}")
    return lines


def target_at(nodes: Sequence[Node], x: float, y: float) -> Node | None:
    """The element under a point: the smallest one there, preferring ones that do something."""
    under = [n for n in nodes if n.rect is not None and n.rect.contains(x, y)]
    if not under:
        return None
    if items := [n for n in under if n.role == "menu item"]:
        return items[-1]  # an open menu covers what is beneath it, and its submenu covers the menu
    acting = [n for n in under if n.role not in ("container", "window", "dialog")]
    pool = acting or under
    return min(pool, key=lambda n: n.rect.area if n.rect else float("inf"))
