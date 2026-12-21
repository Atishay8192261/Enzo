# ADR 0101 — Home is one board of cards, and Enzo builds panels for it

- **Status:** Accepted (2026-12-18, Atishay: "The scene and docs both are good"); proposed (2026-12-17), Claude, at Atishay's request: "rather than having news feed and every other
  tab … library, feed, ideas, goals … can we have it more like the reference app, how [it] has widgets … and cards … people won't
  bother clicking and going there … try to mimic [the reference app] and its flow and its card and its widgets, no matter how much
  revamp of backend and front end is needed."
- **Builds on:** ADR 0100 (the new look), 0051 (feed), 0053 (daily brief), 0059 (ideas and the main chat), 0031
  (watches: a dry run and a yes before anything runs on its own), 0021/0022 (the runner and `/events`).
- **Design:** `docs/design/new-look.md`, sections 1 and 6 (Home).
- **Spec:** §9 (clients), §10.1 (seeing background work), §12.3–12.4 (approval before acting on its own). No spec
  change: the spec says what the user can see and do, not which page it lives on.

## Context

The web app has a separate page for each thing Enzo keeps: Feed, Ideas, Goals, Library, Running now. Each one waits
for the user to open it, and Atishay's point is that nobody will. The reference app puts everything on one Home column instead:
cards that say what needs you and what happened, then widgets ("panels") that show live numbers, and a "Create a new
panel" card where the user asks for a new one in words. ADR 0100 already made Home a column of cards, but it still
treated Feed, Ideas and Goals as cards holding the old lists, and left generated panels out.

The reference app's panels are code the agent writes and the app runs in a sandbox. Enzo runs on the user's own computer with
their accounts signed in, so running model-written code in the page is a risk we do not need: almost every panel in
the references is a number, a list, a small table or a short summary.

## Decision

1. **No more Feed, Ideas, Goals, Library or Running now pages.** Their content becomes cards on Home. The places are
   Home, Chat and Projects (ADR 0100), plus Settings. Everything stays reachable: each card opens what it is about,
   and search finds saved files and old items.
2. **Home is ordered in bands,** top to bottom, and a band with nothing in it is not shown:
   1. **Set up** (until done): the next thing to connect.
   2. **Needs you**: approvals waiting, drafts to review, a watch or panel waiting for its yes. Keycap action cards.
   3. **Today**: the daily brief (ADR 0053), as a two-tone summary with its lines.
   4. **Happened**: what Enzo did on its own since the user last looked (the feed's items), one card each, newest
      first, with work still running on top (a shimmer while it runs, a check when done). A card goes away when
      dismissed; all of them are marked seen when Home has been on screen. Older items stay in their chats.
   5. **Suggestions**: Enzo's open ideas, one card each, with `Try` and `Dismiss`. The user's own ideas are a list
      inside the Ideas panel.
   6. **Panels**: built-in ones (Goals, Ideas, Saved) and the ones the user asked Enzo to build, in the user's order.
   7. **New panel**: a card with a one-line box ("What should this panel show?") and example prompts.
3. **One request draws Home:** `GET /home` returns the bands, composed on the server from the stores that exist
   today (feed, approvals, drafts, brief, ideas, goals, library, runs, panels). The apps redraw it on the `/events`
   messages they already get. The old endpoints stay for the terminal and the phone.
4. **Panels are data, not code.** A panel is a title, an icon and up to six **blocks**, each one of a fixed set the
   app knows how to draw:
   - `summary`: one or two two-tone sentences (`**bold**` is the only markup).
   - `stat`: a big value, a label, and an optional change with an up or down arrow (no red or green; arrows only).
   - `list`: up to 8 rows of title, detail and a right-hand value. A row may also carry `spark` (2 to 24 numbers,
     drawn as a small line with a dotted line at the first one) and a `change` (an arrow and words under the value),
     as in the reference app's market panel (added Dec 2026).
   - `table`: up to 4 columns and 8 rows.
   - `bars`: up to 24 numbers drawn as a small bar line, with a first and last label.
   - `progress`: a label, a value and a maximum.
   - `tiles`: up to 4 small tiles, each a value and a label.
   - `moves`: an optional label and up to 8 rows of label, number and words, each drawn as a bar from the middle
     (right for up, left for down, against the largest), like the reference app's "Today's move" (added Dec 2026).
   Every string is shown as plain text, cut to a length the block sets. Links are only the panel's own `Open` (its
   chat). The server validates blocks with a schema and refuses anything else; the app never runs anything a panel
   holds.
5. **Enzo fills a panel by running its prompt on a schedule.** A panel stores the user's words ("my packages: what
   is coming and when"), an interval (hourly at most often; daily by default) and the last blocks. A refresh is a
   background run in the panel's own chat, like a scheduled task: the same tools, the same approvals, the same
   spending record. It ends by calling `show_panel(blocks)`; a run that ends without it, or with blocks that fail
   the schema, keeps the old blocks and marks the panel "Could not refresh" with the reason. A run that needs an
   approval puts the panel in Needs you. `Refresh` on the panel runs it now. Refreshes run only while Enzo runs (a
   missed one runs once when it starts again), and what they read is outside content, as always.
6. **A yes before a panel runs on its own** (as watches, ADR 0031). The user asks in words, on the New panel card or
   in any chat. Enzo calls `make_panel(title, prompt, every)`, which runs the prompt once and shows the result in the
   chat as a preview card with `Add to Home`. Only that click saves it and starts the schedule. Editing a panel's
   prompt or interval asks again the same way.
7. **Built-in panels are drawn from Enzo's records,** with no model call: Goals (open goals with their steps as
   progress), Ideas (the user's own), Weather (8), Saved (the last files kept in the library, and `Add`). They can be hidden, not
   deleted.
8. **The Weather panel** (added Dec 2026, from the reference designs) is built in too, and first. Until the user
   presses `Share your location` it shows only that button, and nothing about where they are leaves the browser.
   The press asks the browser for its location; the app sends the coordinates to the user's own Enzo
   (`POST /home/weather/location`), which rounds them to two decimals (about a kilometre) and keeps them in
   `home.json`. Enzo then asks Open-Meteo (free, no key, no account) for the current temperature, feels-like,
   conditions and sunset at those rounded coordinates, at most every 30 minutes, and draws a `summary` and `tiles`.
   No model call. `Forget my location` in its menu deletes the record (`DELETE /home/weather/location`) and the
   panel asks again. A hidden Weather panel asks Open-Meteo nothing. If Open-Meteo does not answer, the panel says
   so and the rest of Home loads. The hosted demo has no Weather panel and refuses a location (ADR 0103).
   Fahrenheit where the browser's region uses it, Celsius elsewhere.
9. **Panel menu:** `Refresh`, `Edit` (opens its chat with the prompt), `Move up`, `Move down`, `Remove`. No drag and
   drop in the first version.
10. **Home as the whole window (wide screens):** beside the open Home column, a second round button, `Show Home full
    window`, opens Home across the whole window, as the reference app's full-screen Home. The address is `#home`, so Back returns.
    The controls become the phone's: search on the left and `Home | Chat | Projects` with Home current; the message
    box stays at the foot. `Chat` brings back the column beside the chat.

## Consequences

- The web app loses five pages and their tests move to the Home cards and panels. The terminal keeps `/feed`,
  `/ideas` and `/goals` as they are.
- A new table, `panels` (id, title, icon, prompt, every, position, blocks, refreshed_at, state, reason, chat id,
  hidden), and a migration. Panel runs reuse the scheduled-task runner, so stops, backoff, restarts and spending need
  no new code paths.
- Each user-made panel costs one model run per refresh. The preview card says how often it runs, and Settings →
  Spending shows panel runs on their own line.
- Left out on purpose: model-written code, live per-minute refresh, colored up/down, drag and drop, sharing panels.
  A panel filled straight from a watch's reading (no model call) is a possible later step.

## How to verify

1. With no accounts, Home shows Set up first and no empty bands.
2. Approve a draft from its Needs you card; the card goes away and the chat shows the approval.
3. A finished scheduled task shows in Happened; dismissing it removes it; reloading after Home was on screen shows it
   as seen.
4. Ask on the New panel card for "the weather in Paris this week". The chat shows a preview with `Add to Home`. Before
   the click, `GET /home` has no such panel. After it, the panel is on Home, and `Refresh` runs it again.
5. A refresh whose blocks fail the schema keeps the last blocks and shows "Could not refresh".
6. Feed, Ideas, Goals, Library and Running now no longer appear as pages; each item is reachable from Home or search.
