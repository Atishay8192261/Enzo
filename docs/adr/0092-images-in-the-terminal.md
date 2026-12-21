# ADR 0092 — Images in the terminal

- **Status:** Accepted (2026-12-17).
- **Backlog:** R2-07 (the remaining part of #35).
- **Spec:** §10.3 (plain words), §11.2 (media with provenance).
- **Builds on:** ADR 0008 (OpenTUI), 0017 (terminal), 0033 (images in messages), 0038 (files a reply made).

## Context

The terminal showed an image the user attached as the tag `[Image 1]` and an image Enzo made as a file line (`▤ dot.png`
and where it is). What the code looks like today:

- **The renderer.** `@opentui/core` 0.9.2 (the terminal app is OpenTUI, not Ink) owns the screen and draws a cell grid. It
  has a native `<image>` node (`ImageRenderable`, also in `@opentui/react`): a node in the scene graph that takes a path, bytes
  or a URL, decodes PNG, JPEG, GIF and WebP natively, keeps the picture's shape inside the box it is given, and draws it with
  the Kitty protocol, sixel, or half-block cells. It sits in the same layout as text, so scrolling, clipping and resizing are
  the renderer's job. There is no raw-output node and none is needed.
- **Where the bytes come from.** There is no endpoint that returns an uploaded image by id (`POST /images` only keeps it), and
  a chat read back from the gateway has only the ids. Files Enzo made are in the Enzo folder: `GatewayClient.file(path)` returns
  them (`DeliveredFile.path`, ADR 0038). No server change is made.
- **The placeholder.** `userText` (`@enzo/chat`, shared with the web app) turns an image the words do not name into `[image]`.
  The terminal always names its images with `[Image N]` tags, so `[image]` appears only for images from other apps or from
  a chat read back.

## Decisions

| # | Decision | Why |
|---|----------|-----|
| 1 | **Inline, drawn by the renderer's own `<image>` node.** Not raw escape sequences written to stdout, and not a full-screen viewer. | Raw sequences inside a scrolling, reflowing transcript would be written behind the renderer's back and corrupt the layout, and the renderer already does the Kitty and sixel encoding (chunked base64 and cell-based sizing included). The node cannot corrupt the screen, so the backlog's "inline images" is met without a gap. |
| 2 | **Support is read from the environment only, never asked of the terminal.** Off unless a rule matches. `ENZO_IMAGES=off\|kitty\|sixel\|iterm` overrides all rules (`iterm` means `sixel`; anything else is ignored). Rules, in order: `TMUX` or `STY` set: off (they swallow image sequences); `KITTY_WINDOW_ID`, `TERM=xterm-kitty`, `TERM_PROGRAM` of `ghostty` or `WezTerm`: Kitty protocol; `TERM_PROGRAM=iTerm.app` or `LC_TERMINAL=iTerm2`: sixel; else off. | No escape-sequence round trip (the renderer's own start-up queries are its business). Ghostty and WezTerm speak the Kitty protocol, so one rule covers three terminals. |
| 3 | **iTerm2 gets sixel, not its own `File=inline=1` protocol.** | The renderer has no iTerm2 protocol, and writing it by hand is the raw output decision 1 rules out. iTerm2 reads sixel. Where the renderer cannot get the pixel size of a cell it draws half-block cells instead, so the worst case is a rougher picture, never broken text. |
| 4 | **Where the image comes from.** An image the user attached is shown from the file they dragged (read by the renderer from its path) or the clipboard's bytes, both remembered in memory by the gateway's image id for this run only. An image Enzo made (`DeliveredFile` with a PNG, JPEG, GIF or WebP type) is fetched with `file(path)` when the reply arrives. Nothing is stored or added to the SDK. | No server endpoint exists (Context). An image the app did not attach itself (an old chat, another app) keeps `[image]`: its bytes are not reachable. |
| 5 | **Size.** Drawn at most 60 columns wide (and 10 less than the window), at most 20 rows and half the window tall, in the shape of the picture (a cell is taken as twice as tall as wide until the image is loaded). A file over `MAX_IMAGE_BYTES` (20 MB, the gateway's own limit) is never fetched. | Cell-based sizing, no pixel arithmetic. |
| 6 | **The fallback names the file.** When drawing is off, or the file cannot be decoded or read, a dim line `[image: /path/to/shot.png]` follows the message, under the `[Image N]` tag that stays as the user typed it. A pasted image has no path, so only its tag shows. An image Enzo made already shows its name and where it is (`▤ dot.png`, `~/Enzo/...`), unchanged. | The shared `userText` is left alone (the web app uses it); the path is added where the terminal renders the message. |
| 7 | **Images in an old chat (added 2026-12-18).** `GET /images/{id}` (ADR 0033) returns the kept, cleaned copy; `GatewayClient.image(id)` reads it. An image the app did not attach in this run is fetched by its id and drawn where the terminal can. When drawing is off nothing is fetched, and an image the gateway no longer has keeps `[image]`. | The ids were already in a chat read back; only the bytes were missing. |

## Not built

- **Hand-written Kitty and iTerm2 encoders.** The renderer does the Kitty encoding. See decisions 1 and 3.
- **A full-screen viewer, or opening the system viewer.** Not needed once images are inline.
- **Inside tmux or screen.** Off by default; `ENZO_IMAGES=kitty` forces it, for tmux set up to pass images through.

## Limits (honest)

- Not checked on a real Kitty, Ghostty, WezTerm or iTerm2: no such terminal was available. Tests drive the renderer's test
  screen, which checks that the app asks it for an image node with the right protocol, and the decode-failure and size paths,
  not what the terminal paints.
- Whether a partly scrolled image is clipped cleanly by every terminal is the renderer's behaviour, unverified here.
- iTerm2 through sixel is the least certain pairing.
