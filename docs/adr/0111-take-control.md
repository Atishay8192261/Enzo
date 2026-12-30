# ADR 0111 — Take control of Enzo's browser

- **Status:** Accepted (2026-12-18), Claude, at Atishay's request (the UI plan "Take over", which he OK'd
  planning). This ADR is the security answer to that plan's four questions, and the server part.
- **Builds on:** ADR 0093 (login vault, card sign-in), the browser preview (masked screenshots), the
  network guard (approved sites only), SameSiteOnly (gateway/origin.py).
- **Spec:** §12 (browser). No spec change to what Enzo itself may do.

## Context

Some steps are the user's to do: a CAPTCHA, a sign-in with a one-time code, a box only they may tick.
Today Enzo can only stop and say so. The UI plan adds a Take control button on the browser view so the
user drives Enzo's own browser for a moment and hands it back.

## Decision

The four questions, answered:

1. **Live link or faster preview?** A faster preview. While the user has control the web app polls
   `GET …/browser/control/frame`, at most one frame every 0.2 s, and sends each click, key or scroll as
   its own `POST …/browser/control/input`. No WebSocket and no video stream: every frame goes through
   the same masked screenshot as today, and the same approved-site check.
2. **Do approved sites apply to the user's own clicks?** Yes. The network guard already blocks any top
   navigation off the approved sites, whoever caused it. On top: input is refused while the page is off
   the approved sites (except Back, so they can return), and a frame of such a page is refused (409).
   A blocked link leaves Chrome's own error page; the UI shows that frames stopped and offers Back.
3. **Are password, card and code boxes masked on the user's own screen?** Yes. Frames are the same
   redacted screenshots the preview uses, so a secret never leaves the browser as pixels, even to the
   user who typed it. Typed text is never logged or stored.
4. **Can Enzo ask for control?** Yes, with a card (`browser_ask_control`). The card grants nothing: the
   user starts control themselves from the browser view, and answers the card after they hand back. The
   card names the site from the page, never the brain's words. The card's id does not depend on the page,
   so it is the same card when Enzo's turn resumes.

   The card must survive a reload: `GET /conversations/{id}` carries `browser`, the site the open task is on, so a
   reopened app shows the browser view and its Take control button again (found on the laptop, 2026-12-22).

The rules:

- **Web app only.** `POST …/browser/control` needs an `Origin` header (SameSiteOnly already refuses a
  foreign one), so a script or a link can't start control. It returns a secret control id once; every
  frame, input and hand back needs it (compared in constant time). `GET …/browser/control` shows only
  whether control is on, the site and the timers, never the id.
- **One person at a time.** A second start gets 409 until the first hands back or times out.
- **Enzo waits.** While the user has control every browser step Enzo tries is refused ("the user has
  control of the browser right now"). The session is not closed at the end of a turn while controlled.
- **Enzo learns only the span.** After hand back Enzo's next look gets one note: "The user had control of
  the browser from 10:02 to 10:05 UTC (they handed it back). Look at the page again before the next
  step: it may have changed." Nothing the user typed or saw is kept.
- **Limited input.** Clicks inside the page (single or double), text up to 500 characters, an allow list
  of keys (Enter, Tab, Shift+Tab, Backspace, Delete, Escape, arrows, Home, End, PageUp, PageDown, Space),
  scroll, Back. No key chords, so no browser shortcuts. File pickers and downloads stay blocked and
  dialogs dismissed, as for Enzo.
- **Time limits.** Control ends after 5 minutes with no input or 20 minutes in all. The browser's own
  idle close is re-armed, so an abandoned session still closes.
- **Off in the hosted demo.** All routes answer 403 and the ask tool is not registered.

## Consequences

- New: `browser/control.py`, `gateway/browser_control.py`, the `browser_ask_control` tool, five routes.
- The UI agent builds the button, the frame view and the input capture against these routes.
- Frames are screenshots (JPEG since the live view, ADR 0099), so control feels slower than a real remote desktop. Good enough for a
  CAPTCHA or a code; not for long work.
- Tests: `tests/gateway/test_browser_control.py` (fake page: holder only, one at a time, web app only,
  bad input refused, off-site refused, time limits, pacing, demo off, turn end) and
  `tests/browser/test_control.py` (real Chrome: inputs reach the page, password stays masked, navigation
  to another site blocked, the card).
