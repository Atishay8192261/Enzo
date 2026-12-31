# ADR 0035 — Enzo uses the user's desktop apps: approved once per task, its own yes for what matters

- **Status:** Accepted (2026-11-30). Decided with Atishay (2026-11-20): laptop use is approved
  once per task, then Enzo clicks and types on its own; it still pauses with the exact action
  before anything irreversible; a visible sign and one key that stops it; macOS Screen Recording
  and Accessibility granted once, checked by `enzo doctor`.
- **Spec:** §7 (typed tools), §10.3 (no tool names), §12.2–12.5 (authority, gating, injection,
  discretion), §14 (honest limits)
- **Builds on:** ADR 0027 (browser use: approve-once task cards, irreversible-step rules, pins,
  sign + Esc, turn hooks), ADR 0033 (images: screenshots reach vision models), ADR 0029 (outbound
  check on typed text)

## Decision

1. **One interface, two backends** (`enzo.desktop.base.Backend`, blocking, run on one worker
   thread because X11 and the accessibility APIs are not thread-safe):
   - **macOS** (`enzo.desktop.mac`, PyObjC 13): `screencapture -x -m` after
     `CGPreflightScreenCaptureAccess`; windows from `CGWindowListCopyWindowInfo`; elements from
     `AXUIElement` (focused window, `AXSecureTextField` = password field, `AXDefaultButton`,
     `AXManualAccessibility` for Electron apps); input with Quartz events (`CGEventPost`, text as
     Unicode strings so any layout works); apps from `NSRunningApplication` plus the window list
     (the workspace list only updates with a main run loop); `AXFrontmost` then `open -b` to bring
     an app forward; `open -a` to open one. Checked against PyObjC 13.1's metadata (signatures,
     constants); run on a Mac only by the laptop test.
   - **Linux X11** (`enzo.desktop.x11`, python-xlib 0.33 + jeepney): root window `GetImage`,
     XTEST input (a spare key code for characters the keymap lacks, like xdotool), EWMH
     `_NET_ACTIVE_WINDOW` (raise + focus without a window manager), desktop entries to open apps,
     and AT-SPI read directly over D-Bus (`enzo.desktop.atspi`, no PyGObject). Wayland is refused
     in plain words (it allows no screen reading or input without a portal prompt each time).
2. **Tools** (`enzo.desktop.tools`): `computer_start` (task + apps; gated, approved once),
   `computer_look` (screenshot + elements; only for brains that can see), `computer_read`,
   `computer_click` (ref or a point on the latest screenshot), `computer_type` (ref or where the
   keyboard is; `replace` for one-line fields), `computer_press` (`cmd+s`, `enter`, …),
   `computer_scroll`, `computer_open_app`, `computer_finish`. Every result is fenced as untrusted.
3. **What the brain sees:** the front window's elements as lines like `- button "Send" [ref=c7]`;
   refs keep their element across reads (keyed by its place in the window). Password fields show
   only "filled (hidden)"; card numbers keep their last four digits. Screenshots black out every
   window of an app outside the task (the menu bar stays) and every password/card/code field,
   and are scaled once to fit 1280 px and every configured brain's vision limits, so each brain
   gets the same pixels and a point on the image maps to one point on the screen.
4. **Asks, per call** (`Prepared.ask`, the browser's rules in `enzo.desktop.rules`):
   a click whose app label **or** the brain's own words say send/post/buy/pay/delete/confirm
   (the card lists what the window's fields hold, secrets masked); Enter in any text field but a
   search box (chat boxes send on Enter, even multi-line ones), on a risky focused button or with
   a risky default button, Cmd/Ctrl+Enter, Cmd+Shift+D; Delete outside a text field; typing into
   a password, card or one-time-code field, a Luhn card number, or text that looks like a secret;
   opening an app outside the task (a yes adds it). When Enzo cannot tell what has the keyboard,
   Enter and Delete ask.
   **Update (security review, Dec 2026, M8):** a click landing in another app used to ask only
   "add the app", though Enzo cannot read that app's elements and so cannot tell whether the
   click presses its Send or Delete; and `computer_type` typed control characters, so a `\r`
   pressed Enter and DEL deleted without the key checks. Now a click that lands in another app
   is refused (the brain opens that app first, which asks when it is new, and clicks there are
   checked as usual), and text with a control character (other than a line break) is invalid:
   keys go through `computer_press`.
5. **Never done, whatever is approved:** typing a password, card number or secret that is not in
   the user's own message this turn (never from memory or the screen: the user types it
   themselves); driving terminals (they run commands and show Enzo's own cards), web browsers
   (websites go through ADR 0027; a browser can show Enzo's web app), System Settings and
   password managers; system-wide shortcuts (Cmd+Space, Cmd+Tab, Alt+F2, Ctrl+Alt+T…; on Linux
   any Super combination).
6. **Pins** (§12.3): each step is pinned (salted hash) to the app, window, element (role, name,
   frame) and, for a step that asks, the fields' content. A changed window asks again; a step
   whose target moved after its check is refused and the brain looks again. Every step first
   brings the task's app back to the front (the user went to Enzo to approve).
7. **Sign and stop:** `computer` events (`{"app": …}`, null at the end) give "Enzo is using your
   computer: <app> · esc stops it" in the terminal and a banner with Stop on the web; a desktop
   notification at the start says the same. **Esc anywhere** stops the turn and the task: an
   active (not listen-only) Quartz event tap on macOS (needs only Accessibility; listen-only would
   need Input Monitoring), the RECORD extension on X11. Enzo's own Esc presses are ignored (macOS:
   the event's sender pid; X11: a count of its own). The key is passed on, never swallowed.
8. **Lifetime:** like the browser (ADR 0027 #12): one task at a time across chats (one screen);
   it ends with its turn (kept 10 minutes while a card waits), on a new message, on Stop, on Esc
   anywhere, and at shutdown. Ending lets go of every key and button; apps stay open.
9. **Permissions:** macOS grants Screen & System Audio Recording and Accessibility to the app
   Enzo was started from (Terminal, iTerm…; `responsible_app` names it). `enzo doctor` and a task
   that cannot start say which is off and the exact System Settings path. `ENZO_DESKTOP=0` turns
   the tools off; by default they exist where there is a screen.
10. **Privacy:** screenshots go only to the chosen vision model, are kept in the image store with
    provenance (tool, brain, chat), and never logged; typed text passes the outbound check.

11. **Where a click lands (#86):** macOS lists the system's own windows with the apps' (the
    Dock keeps a layer over the whole screen at level 20; Notification Center, Control Center).
    Windows of a process that is not an app in the Dock are overlays (`enzo.desktop.mac_windows`,
    pure and tested with window lists as macOS returns them). Clicks and scrolls pass through
    an overlay only when it is as big as a display (the Dock's layer) or it is Enzo's own sign
    (`see_through`, `window_at`). Any other overlay at the point (a password prompt, a
    notification, Spotlight) takes the click itself, so Enzo refuses it: it is no app the task
    approved. Before, such a click counted as the app's beneath, so an approved click in Notes
    could press Allow on a system dialog. Not covered: the Dock's icons sit in that full-screen
    layer, so a click on one still counts as the app beneath. Screenshots ignore an overlay covering the whole screen (smaller ones,
    a banner, stay black). The menu bar belongs to the app in front. Window bounds, AX positions
    and Quartz mouse events are all global points (top left of the main display); a screenshot
    point maps back through the screen's size in points, so the backing scale never enters a
    click. `desktop.shot` logs the mapping; `desktop.no_window` logs the point and the windows.

12. **Following Enzo in the app (#87):** the user watches the app, not the chat, so:
    - A card in the middle of a computer or browser task is also a notification on this computer
      (never Telegram: Atishay, 2026-12-03)
      ("Enzo is waiting for your OK", "<app or site> · approve or decline in Enzo"; the task's own
      card is not: the user just asked). In the terminal it rings the bell once and has a double
      border titled "Enzo is waiting for your OK"; cards outside a task stay as they were.
    - Each desktop step says "· via Enzo's desktop control" (the step's own words are cut first,
      never that).
    - On the screen itself: a pill at the top ("Enzo is using Notes · esc stops") and an orange
      ring around the element of each click, typed field or scroll (a small square for a click by
      position). A helper process draws them (`enzo.desktop.overlay`; AppKit needs a main thread
      of its own, the gateway's runs asyncio), told by JSON lines on stdin and answering `ok` once
      drawn. macOS: borderless non-activating panels at the status-bar level on every Space,
      ignoring the mouse, kept out of screen sharing; an accessory app, so the window list counts
      them as overlays (#11). X11: override-redirect windows with an empty input shape. They hide
      while Enzo takes a screenshot and reads the window list (the brain never sees them, and
      they are never masked as an overlay), come up after the app on each step (above it even
      with no window manager), and go with the task; all sign
      calls run on the desktop thread, so a step still on its way when the task closed never
      brings them back. A helper that cannot start or stops answering (2 s) is dropped and the
      task goes on: the chat still has the sign.
    - Not built: the persona in the status bar (no decision yet).

13. **The same help for every model (2026-12-29):** on Dec 2 a small model only opened apps and never got
    on. Reading the code for what Enzo itself did to it found six causes besides the clicks (#11):
    - An app that was still opening, or running with every window closed, gave an empty first view. Enzo now
      waits for its window (5 s), opens a closed one again, and says so when there is none.
    - macOS lists every row of a list, on screen or not, so a long one filled the 400 elements before the rest
      of the window was read. Rows scrolled away are left out (`enzo.desktop.walk`), as on Linux.
    - The middle of a long page was a point far off the screen. An element's frame is now the part that shows.
    - Menus were not in the view at all. The app's menu bar is (without Apple's own menu), and an open
      menu's items.
    - A click that did nothing looked like one that worked. The view now says when a step changed nothing.
    - A turn ended after 16 replies, though Enzo asks for one step per reply here: 40 in an app or on a page
      (`SCREEN_STEPS`). Every 20th step still asks after outside content (ADR 0104).

## Limits (honest)

- macOS is verified only against PyObjC's metadata here; the laptop test runs it for real
  (docs/ops/desktop.md). Newer macOS versions may ask again for Screen Recording from time to
  time (not checked here).
- Decision 13 is tested on a fake desktop and, for what Linux shares, a real app on Xvfb. The macOS part (menus, scroll
  areas) has not run on a Mac.
- Labels can lie: an app could call "Send" something else. The brain's own words also count,
  and Enter in fields asks, but a mislabelled button in an app with no accessibility can slip.
- Apps that share no elements get no refs and no secret masking beyond Enzo's text rules.
- Only the main display; other windows of an approved app may hold password fields Enzo does not
  black out (only front windows are read). A sandboxed app's Save panel is treated as the app's.
- Overlays (#86): a click by position on the Dock's icons over an app's window counts as the
  app's; an overlay that covers the whole screen is not blacked out, so what it draws (if it is
  Notification Center's, a banner) shows over the task's app. Which overlay macOS 26 puts in
  front of apps is inferred from the code and the issue, not yet seen in a laptop log.
- A stop pressed while a card waits ends the task but no open stream hears it until the next turn.
- Typed text is in the call's arguments (transcript, card details), as with the browser.
- The macOS pill and ring (#87) are written against AppKit's API but run only on the laptop
  test; X11 is tested on Xvfb with a real app. Each screenshot hides them for a moment (a short
  flicker). They show on the main display only.

## Consequences

- New dependencies: `python-xlib`, `jeepney` (Linux); `pyobjc-framework-Quartz`,
  `-ApplicationServices`, `-Cocoa` (macOS). CI installs Xvfb, xdotool, at-spi2-core and GTK to
  drive a real app (`tests/desktop/postbox.py`).
- Live check: a mock vision model drove the real gateway and Postbox on Xvfb from the terminal
  app in a pty (one card for the task, Send paused with the window's content, a remembered
  password refused, the app logged exactly one send, Esc in Enzo and Esc on the desktop stopped
  it, the sign came and went).
