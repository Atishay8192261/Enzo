"""`enzo doctor` says whether Enzo can use this computer's apps, and how to fix it (ADR 0035)."""

import importlib
import subprocess
import sys
import types
from typing import Any

import pytest

from enzo import cli
from tests.desktop.xdesk import XDesk


def test_doctor_reports_the_display_and_the_accessibility_bus(x_env: XDesk) -> None:
    lines = cli._check_desktop()
    assert lines[0] == (cli.OK, f"Desktop apps (Linux (X11)): Display {x_env.display}: 1280x800")
    mark, line = lines[1]
    assert mark == cli.OK
    assert line.startswith("Desktop apps (Linux (X11)): Accessibility: ")


def test_doctor_says_when_there_is_no_screen_or_it_is_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    assert cli._check_desktop()[0][1].startswith("Desktop apps: no screen here")
    monkeypatch.setenv("ENZO_DESKTOP", "0")
    assert cli._check_desktop() == [(cli.NOTE, "Desktop apps: off (ENZO_DESKTOP=0)")]


def fake_macos(monkeypatch: pytest.MonkeyPatch, *, screen: bool, access: bool) -> None:
    """PyObjC's modules as far as the permission checks go (the real ones exist only on a Mac)."""
    quartz: Any = types.ModuleType("Quartz")
    quartz.CGPreflightScreenCaptureAccess = lambda: screen
    for name in (
        "kCGEventFlagMaskCommand",
        "kCGEventFlagMaskShift",
        "kCGEventFlagMaskAlternate",
        "kCGEventFlagMaskControl",
        "kCGEventFlagMaskSecondaryFn",
    ):
        setattr(quartz, name, 0)
    ax: Any = types.ModuleType("ApplicationServices")
    ax.AXIsProcessTrusted = lambda: access
    ax.AXUIElementCreateSystemWide = object
    ax.AXUIElementSetMessagingTimeout = lambda *_a: 0
    appkit: Any = types.ModuleType("AppKit")
    appkit.NSWorkspace = types.SimpleNamespace(sharedWorkspace=lambda: None)
    for name, module in (("Quartz", quartz), ("ApplicationServices", ax), ("AppKit", appkit)):
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setitem(sys.modules, "CoreFoundation", types.ModuleType("CoreFoundation"))
    monkeypatch.delitem(sys.modules, "enzo.desktop.mac", raising=False)


def test_on_a_mac_doctor_names_each_permission_and_where_to_turn_it_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_macos(monkeypatch, screen=False, access=True)
    monkeypatch.setattr(sys, "platform", "darwin")
    mac = importlib.import_module("enzo.desktop.mac")

    monkeypatch.setattr(mac, "responsible_app", lambda: "iTerm2")
    monkeypatch.setattr(mac, "_may_see_screen", lambda: False)
    (access, screen) = cli._check_desktop()
    assert screen == (
        cli.BAD,
        "Desktop apps (macOS): Screen Recording is off: in System Settings → Privacy & Security "
        "→ Screen & System Audio Recording, turn on iTerm2.",
    )
    assert access == (cli.OK, "Desktop apps (macOS): Accessibility: allowed (iTerm2)")
    fake_macos(monkeypatch, screen=True, access=False)
    again = importlib.import_module("enzo.desktop.mac")

    monkeypatch.setattr(again, "responsible_app", lambda: "Enzo")
    (access, screen) = cli._check_desktop()
    assert screen[0] == cli.OK
    assert access[1].endswith(
        "Accessibility is off: in System Settings → Privacy & Security → Accessibility, turn on "
        "Enzo (not your terminal any more)."
    )


def test_on_a_mac_a_picture_that_never_comes_is_not_waited_for(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """macOS asks again about once a month: its question can stay open, or get a no."""
    fake_macos(monkeypatch, screen=True, access=True)
    mac = importlib.import_module("enzo.desktop.mac")
    monkeypatch.setattr(mac.MacBackend, "screen", lambda _: None)

    def open_question(command: list[str], **kw: Any) -> None:
        raise subprocess.TimeoutExpired(command, kw["timeout"])

    def refused(command: list[str], **_kw: Any) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess(command, 1)

    for run in (open_question, refused):
        monkeypatch.setattr(mac.subprocess, "run", run)
        with pytest.raises(OSError, match="may be asking the user"):
            mac.MacBackend().capture()
    assert mac.SHOT_S < 10


def test_on_a_mac_the_page_of_the_switch_that_is_off_opens(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_macos(monkeypatch, screen=False, access=False)
    mac = importlib.import_module("enzo.desktop.mac")
    ran: list[list[str]] = []
    listed: list[str] = []

    def run(command: list[str], **_kw: Any) -> subprocess.CompletedProcess[bytes]:
        ran.append(command)
        return subprocess.CompletedProcess(command, 1)

    monkeypatch.setattr(mac.subprocess, "run", run)
    mac.AX.kAXTrustedCheckOptionPrompt = "prompt"
    mac.AX.AXIsProcessTrustedWithOptions = lambda _: listed.append("access")
    mac.Quartz.CGRequestScreenCaptureAccess = lambda: listed.append("screen")
    assert mac.MacBackend().ask()
    assert ran[-1] == ["/usr/bin/open", f"{mac.SETTINGS_PAGE}?Privacy_Accessibility"]
    mac.AX.AXIsProcessTrusted = lambda: True
    assert mac.MacBackend().ask()
    assert ran[-1] == ["/usr/bin/open", f"{mac.SETTINGS_PAGE}?Privacy_ScreenCapture"]
    assert listed == ["access", "screen"]  # asked too: only then is Enzo in the list
    mac.Quartz.CGPreflightScreenCaptureAccess = lambda: True
    assert not mac.MacBackend().ask()
