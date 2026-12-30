# ADR 0099 — A live preview of Enzo's browser task, never kept

- **Status:** Accepted (2026-12-17), amended 2026-12-30 (a live view instead of a picture every 2 seconds), Claude, for the reference-inspired workspace (#129; the research brief,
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

1. **One read-only call, asked again and again:** `GET /conversations/{id}/browser/preview` returns the browser task's
   page as it is now, as `image/jpeg`. The web app asks while a browser step is shown as running, and asks again as soon
   as a picture comes, so the page moves while Enzo works. It stops when the step ends, the chat is off screen or the
   tab is hidden. There is no stream: one picture is on its way at a time, so a slow network gets fewer pictures and
   never old ones, and when nobody looks nothing runs.
   Until the first answer comes, the thread shows the empty 4:3 frame with Enzo's mark, "Opening the browser…",
   Minimize and Stop, so the step shows at once; a 404 (no browser task) takes the frame away.
2. **Access:** the gateway token (ADR 0097), like every chat route. The chat must exist and not be in the trash.
3. **Redaction:** the same picture as `browser_screenshot`. Password, card and one-time-code fields are blacked out
   (§12.5), in the page and in the frames inside it (a shop's card fields are often a payment company's frame). Enzo
   paints the picture, not the page, so nothing flashes in the browser's own window. The page can change while a picture
   is taken, so the fields are read before and after it, and a picture counts only when they are the same and in the
   same places; otherwise another is taken. The approved site is checked before and after too: a page outside the
   approved sites is not shown (409 "the page is on <site>, which is not an approved site"). The preview shows only
   what the user already approved Enzo to open.
4. **Never kept:** the picture is not saved in the image store, the chat, the trace or the logs, and nothing about it
   is logged beyond the request line. The reply carries `Cache-Control: no-store`. Closing the task or the gateway
   leaves nothing behind.
5. **Lifecycle:** the call answers 404 when the chat has no browser task (none started, closed, idle-closed or lost in
   a restart). It never starts a browser, and it does not keep one alive: it neither resets nor cancels the idle timer
   that closes an unused task.
6. **Never in the way, and never waiting:** it does not take the task's lock, so the page is seen while a step runs. It
   only reads the page: no click, no scroll, no navigation. It does not raise the "Enzo is using the browser" notice: the
   user is the one looking. A blank first page answers 409 "still opening", so the app keeps its opening frame.
7. **Pace:** the gateway sets it. At most 10 pictures a second, and about 3 when the page stands still (the picture is
   the same as the one before). Windows that ask at the same time get the same picture, so a second window costs nothing
   more.

## Measured (2026-12-30, scripted steps, Chromium 158 without a window, 4 cores, a page of 1,200 cards)

| Way | Pictures a second | Longest wait | The job took |
| --- | --- | --- | --- |
| nobody looks | | | 7.1 to 7.8 s |
| before: a PNG every 2 s, waits for the step | 0.5 | 2.4 s | 8.6 s |
| PNG, not waiting | 3.9 | 0.5 s | 14.5 s |
| **JPEG at the page's own size, not waiting (this)** | **7** | **0.5 s** | **7.2 to 7.4 s** |
| Chrome's screencast, blacked out here | 6.7 | 0.4 s | 7.4 s |

On a sign-in page, where the fields are painted out, it is 4 to 5 a second. One picture is about 65 KB. Looking costs
about a third of a core while the page moves and a sixth while it stands still. A picture that meets a page change
sometimes never comes from Chrome; it is given up after 1 second.

## Not done

- Chrome's own screencast (`Page.startScreencast`): it is no smoother here (see the table), its frames are older than the
  moment they arrive, so the place of a secret field read then may not be its place in the frame, and it needs a stream
  to every window and a rule for frames nobody reads.
- A field that comes and goes again within the one picture (about 50 ms) is not seen by the reads before and after it: on
  a page made to do this every 20 to 150 ms, 2 of 170 pictures showed one.
- A field whose name, label and hints say nothing, once the site's own "show" button turned it into plain text: Enzo
  cannot tell what it is (as in `browser_screenshot`).
- A preview of desktop control (ADR 0035): screenshots of the user's whole screen carry more than a site the user
  approved. That needs its own decision.
- The terminal client: it has no picture surface for this (R2-07 shows images in chat, not a live panel).

## Consequences

- A user on a headless server can watch a browser task without a window.
- No picture of a page outlives the moment it was looked at, so the preview adds nothing to what Enzo stores.
- Taking control (ADR 0111) shows the same picture, so it is quicker too.
