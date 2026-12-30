# ADR 0099 — A live preview of Enzo's browser task, never kept

- **Status:** Accepted (2026-12-17), Claude, for the reference-inspired workspace (#129; the research brief,
  removed from the repository on 2026-12-18, said: "A browser progress preview needs its own design for user access, redaction, and
  lifecycle before implementation").
- **Spec:** §7.2.4 (live browser task), §10.1 (seeing background work), §11.2 (what is stored), §12.5 (secrets on
  screen), §14 (honest limits). Builds on ADR 0027 (browser use).

## Context

Enzo's browser task runs in its own window, and on a server or a hidden window the user cannot see it. The reference app's
workspace shows the user what background work is doing as it happens. For a browser task, that means a picture of the
page. Enzo can already take a picture of the page: `Session.screenshot()` (used by `browser_screenshot`) blacks out
password, card and one-time-code fields and refuses a page outside the task's approved sites. What is missing is a way
for the user's own app to see it, and rules for who may, what it shows and how long it lives.

## Decision

1. **One read-only call:** `GET /conversations/{id}/browser/preview` returns the browser task's page as it is now, as
   `image/png`, taken when asked. There is no stream and no push. The web app asks while a browser step is shown as
   running, at most every 2 seconds, and stops when the step ends or the panel closes.
   Until the first answer comes, the thread shows the empty 4:3 frame with Enzo's mark, "Opening the browser…",
   Minimize and Stop, so the step shows at once; a 404 (no browser task) takes the frame away.
2. **Access:** the gateway token (ADR 0097), like every chat route. The chat must exist and not be in the trash.
3. **Redaction:** the same picture as `browser_screenshot`. Password, card and one-time-code fields are blacked out
   (§12.5). A page outside the task's approved sites is not shown: the call answers 409 "the page is on <site>, which is
   not an approved site". The preview shows only what the user already approved Enzo to open.
4. **Never kept:** the picture is not saved in the image store, the chat, the trace or the logs, and nothing about it
   is logged beyond the request line. The reply carries `Cache-Control: no-store`. Closing the task or the gateway
   leaves nothing behind.
5. **Lifecycle:** the call answers 404 when the chat has no browser task (none started, closed, idle-closed or lost in
   a restart). It never starts a browser, and it does not keep one alive: it neither resets nor cancels the idle timer
   that closes an unused task.
6. **Never in the way:** it waits at most 2 seconds for the task's lock, then answers 409 "busy", so a preview never
   delays a step or runs between the parts of one. It only reads the page: no click, no scroll, no navigation. It does
   not raise the "Enzo is using the browser" notice: the user is the one looking.
7. **Rate:** a second request for the same chat within 1 second answers 429. The app's 2-second pace stays well inside
   that limit.

## Not done

- A stream (WebSocket or server-sent events) of frames: polling at 2 seconds is enough for "what is it doing", and is
  simpler to reason about.
- A preview of desktop control (ADR 0035): screenshots of the user's whole screen carry more than a site the user
  approved. That needs its own decision.
- The terminal client: it has no picture surface for this (R2-07 shows images in chat, not a live panel).

## Consequences

- A user on a headless server can watch a browser task without a window.
- No picture of a page outlives the moment it was looked at, so the preview adds nothing to what Enzo stores.
- Each preview costs one screenshot of the visible part of the page (tens of milliseconds); the rate limit bounds it.

## Looked at again: a CDP screencast (2026-12-24)

Not worth it. Chrome's `Page.startScreencast` pushes frames as the page paints, before Enzo can black out password, card
and code fields or see that the page left the approved sites; both are done here for each picture. It would also need a
stream to every client and a rule for frames nobody reads. What it adds is motion, and a browser task changes the page
only every few seconds. If the preview should feel quicker, `LENS_MS` can go from 2,000 to 1,000, which the rate limit
already allows.
