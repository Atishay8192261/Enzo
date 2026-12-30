# Enzo's new look

Status: draft for Atishay's OK (2026-12-17). Decision records: ADR 0100, ADR 0101 for the Home board and
panels, and ADR 0102 for the cards that come to you.

This is the design for the web app (`clients/web`). It replaces the current look completely: the layout, the colors,
the type, the themes and the logo. Its inspiration is the reference workspace that Atishay shared: two written reference
documents and 54 screenshots, kept outside the repo. Sizes marked *measured* below were taken from those screenshots
at 1440×900. We take the reference app's ideas: the calm single-thread layout, the sky behind everything, the frosted glass, the
capsule, the solid action pills and the very small number of controls. We do not take the reference app's name, logo, paid fonts,
code or image files. Everything here is Enzo's own, built from scratch.

The first rule of this design is **simple**. When a choice comes up, the answer with fewer controls, fewer options
and fewer screens wins. The current app grew too many places (a chat list, eight links, 14 color themes, 5 type
styles, a header full of buttons). The new app has three places and a settings page.

## 1. The shape of the app

Wide screen, Home open:

```
 ┌──────────────────────────────────────────────────────────────────────────┐
 │ (⌂)                              [ Chat | Projects ]             (⌕)(AJ) │
 │ ┌──────────────┐                ┌────────────────────┐                   │
 │ │ Home card    │                │ Enzo bubble        │                   │
 │ ├──────────────┤                │        You bubble  │                   │
 │ │ Home card    │                │ (● Needs you)      │                   │
 │ ├──────────────┤                │ (✓ Found the page) │                   │
 │ │ Home card    │             (◉)( Message Enzo  + 🎙)│                   │
 │ └──────────────┘                └────────────────────┘                   │
 └──────────────────────────────────────────────────────────────────────────┘
```

Wide screen, Home closed: the same, but the left side shows a large clock instead of the Home column:

```
 (⌂)                               [ Chat | Projects ]              (⌕)(AJ)

  Thu                               Enzo bubble
  17 Dec                                      You bubble
  21:51
                                   ( Message Enzo        + 🎙)
```

Narrow screen (under 1024px): no column, no clock. The capsule has all three: `[ Home | Chat | Projects ]`, with
search on the left of it and the avatar on its right.

- **No chat list.** There is no sidebar of old chats. **Chat** is Enzo's main chat: one thread that keeps going.
  Everything Enzo does in the background reports there or on Home.
- **Three places:**
  - **Home**: what Enzo wants you to see now, as cards. On wide screens, a column the `⌂` button opens and closes
    (the button is filled while the column is open). On narrow screens, a tab in the capsule.
  - **Chat**: the main chat.
  - **Projects**: every other chat. Each one is a project with its own thread.
- **Top right:** a search button and a round avatar with the user's initials. The avatar opens **Settings**
  directly; there is no avatar menu. A small dot on the avatar means an Enzo update is out.
- **Settings** is a narrow page over the sky (section 6), closed with a round `×` at the top right of the window.

### Where everything goes

| Today | New place |
| --- | --- |
| Chat list in the left rail, "New chat", search chats | **Projects** (its list, `+` for a new project) and the search button |
| Main chat | **Chat** |
| Temporary chat | **Projects** → "Temporary chat" row at the bottom of the list |
| Feed, Running now | **Home** → "Happened" cards, running first; a dot on Home when something new arrives |
| Enzo's ideas | **Home** → "Suggestions" cards |
| The user's ideas, Goals | **Home** → the Ideas and Goals panels |
| Daily brief (front page) | **Home** → "Today" card |
| Library | **Home** → the Saved panel, and search |
| (new) Widgets | **Home** → panels Enzo builds when asked ("a panel for my packages"), ADR 0101 |
| Look panel (themes, type) | Settings → **Appearance** (Light, Dark, Auto) |
| Persona (name, personality) | Settings → **Enzo** |
| Settings tabs | Settings rows (same sections; Connectors and Logins joined as **Connections**) |
| Model picker, context meter, Fork, Export, Back | A round **•••** button at the top right of the thread opens them |
| Update banner | A dot on the avatar and a "New version" card at the top of Settings |
| Face (mood) in the header | Removed. The Horizon mark (section 7) is the only Enzo picture |

Nothing the user can do today goes away. Only where it lives changes.

## 2. Color and themes

There are exactly three choices: **Light**, **Dark** and **Auto** (Auto follows the time of day, and the sky follows
it too). The 14 color themes and 5 type styles are removed. A user who had one picked gets Auto.

Tokens live in one file, `clients/web/src/look.css`, as CSS custom properties on `:root` (dark values) and
`[data-theme="light"]`. Names describe the job, not the color.

| Token | Dark | Light | Used for |
| --- | --- | --- | --- |
| `--ink` | `#f5f5f7` | `#1d1d1f` | main text |
| `--ink-2` | `rgb(245 245 247 / .55)` | `rgb(29 29 31 / .55)` | secondary text, muted words |
| `--ink-3` | `rgb(245 245 247 / .32)` | `rgb(29 29 31 / .32)` | hints, placeholders, times |
| `--solid` | `#f5f5f7` | `#1d1d1f` | solid pills: the selected tab, action pills, main buttons |
| `--on-solid` | `#1d1d1f` | `#f9f9fa` | text on `--solid` |
| `--line` | `rgb(245 245 247 / .14)` | `rgb(29 29 31 / .12)` | hairlines around glass |
| `--line-2` | `rgb(245 245 247 / .07)` | `rgb(29 29 31 / .06)` | separators inside a card |
| `--glass` | `rgb(29 29 31 / .62)` | `rgb(255 255 255 / .62)` | capsule, composer, cards, settings groups |
| `--glass-strong` | `rgb(44 44 48 / .82)` | `rgb(255 255 255 / .96)` | Enzo's bubbles, menus, the summary reader |
| `--glass-soft` | `rgb(44 44 48 / .55)` | `rgb(255 255 255 / .38)` | the user's bubbles |
| `--cell` | `rgb(255 255 255 / .06)` | `rgb(255 255 255 / .6)` | tiles and inputs inside a card |
| `--scrim` | `rgb(0 0 0 / .32)` | `rgb(29 29 31 / .18)` | behind menus and dialogs |
| `--attention` | `#ff5a1f` | `#e84a0c` | "needs you": the lens, the microphone while recording |
| `--good` | `#8fe3a8` | `#0f8a4c` | the check in a done pill |
| `--bad` | `#ff7a7a` | `#c93a3a` | failed, errors |

Rules:

- Glass is `background: var(--glass…)` plus `backdrop-filter: blur(40px) saturate(1.4)` and a 1px `--line` border.
  Where `backdrop-filter` is not supported, the `-strong` color is used instead.
- **Cards do not use color.** No green or red badges, no colored icons. Up and down are arrows, a problem is words.
  The only colors in the app are the sky, `--attention` (something needs you), `--good` (the small check in a done
  pill) and `--bad` (it failed).
- **Light mode flips the bubbles:** Enzo's bubbles become near-solid white with dark ink, the user's become pale
  frosted glass, and solid pills become black with white text. In dark mode, both bubbles are dark glass and solid
  pills are white with dark ink.
- Shadows: one only, `--lift: 0 8px 40px rgb(29 29 31 / .12)`, for things that float (menus, the lens, dialogs).

## 3. The sky

Behind every screen sits the sky: a fixed full-window layer (`<div class="sky">`, `z-index: -1`).

- Version 1 is **CSS**, no WebGL: a vertical gradient plus a cloud layer. It has four looks, picked by the local hour,
  and cross-fades over 2 seconds when it changes:

  | Look | Hours | Top → bottom | Theme it pairs with |
  | --- | --- | --- | --- |
  | Dawn | 5–8 | `#5b6a9c → #a7a3c9 → #f0c3b0` | light |
  | Day | 8–17 | `#4f7bb3 → #8fb2d8 → #dce7f2` | light |
  | Sunset | 17–20 | `#4d5a8b → #7c8bb8 → #e8a8a8 → #f1a094` | light |
  | Night | 20–5 | `#141a35 → #1b2447 → #29355c → #374369` | dark |

- **Clouds matter.** The references' light sky is mostly soft, large, white-grey cloud shapes over pale blue, not a
  clean gradient. The cloud layer is four to six large blurred radial gradients (white at 35–60% in the day looks,
  a pale lavender haze at 10–15% at night, brighter near the bottom), drifting very slowly (one loop every 120
  seconds). It stops under reduced motion.
- With Auto, the theme follows the look (Night is dark, the rest are light). With Light or Dark picked, the sky is
  fixed at Day or Night.
- A WebGL sky with live weather is **not** part of this work.

## 4. Type

One set of fonts, no switcher. All three are open-licensed and bundled with fontsource, so nothing loads from the
internet:

| Token | Font | Weights | Used for |
| --- | --- | --- | --- |
| `--font-display` | Newsreader | 500, 300 italic | Home card titles ("Enzo can do more"), the summary reader's title, project names, the Projects explainer's first word |
| `--font-ui` | Inter (variable) | 400, 500, 600; `font-variant-numeric: tabular-nums` | everything else, including Settings titles and the clock |
| `--font-mono` | JetBrains Mono | 400, 500 | code, file paths |

Scale (line height 1.3 times the size unless given):

| Name | Size | Font |
| --- | --- | --- |
| `clock` | 44px / 1.1, weight 400 | ui |
| `display` | 32px (24px under 600px wide) | display 500 |
| `title` | 24px | ui 500 for Settings page titles, display 500 for card and reader titles |
| `body` | 15px / 20px | ui 400 — bubbles, card text, rows |
| `small` | 13px | ui 400 or 500 — pills, labels, the capsule |
| `caption` | 12px | ui 400, `--ink-2` — times, "Read", field labels |

**Two-tone sentences.** A card's summary line shows the key words in `--ink` and the filler words in `--ink-2`, for
example "**3 things** need you today, **the dentist** moved to **4:30**." This is how Home stays readable without
color or bold.

## 5. Space, shape and motion

- Spacing steps: 4, 8, 12, 16, 20, 24, 32, 48, 64px. Nothing else.
- Radius: 12px (tiles, inside cards), 20px (bubbles), 24px (cards, the settings groups, the browser frame), 9999px
  (pills, capsule, inputs, avatar, lens, round buttons). Plain `border-radius`, no SVG squircles.
- Edges fade instead of cutting: the thread and the Home column use a `mask-image` gradient of 48px at the top and
  bottom, so text fades under the top bar and above the composer.
- Motion has one easing, `--ease: cubic-bezier(.3, .7, .35, 1)`, and three durations: 120ms (press), 240ms (enter,
  exit, hover), 800ms (theme and sky changes). Pressed buttons scale to .97. New bubbles and cards come in from 8px
  below with a 4px blur that clears. Everything is turned off under `prefers-reduced-motion: reduce`.

## 6. The pieces

### Top bar
- No bar: the controls float on the sky, 16px from the window's edges. Round buttons (`⌂`, search, `•••`, `×`) are
  44px glass circles with a 16px line icon; `⌂` is `--solid` while the Home column is open. The avatar is a 40px
  circle.
- **Capsule** (*measured*): glass, 44px high, 4px padding; tabs are 13px/500 text with 0 16px padding, 36px high.
  The selected tab is a `--solid` pill. It is centered **over the chat column**, not the window. A tab with news
  shows a 6px dot after its label.

### Chat
- **Column** (*measured*): 512px wide, centered in the space right of the Home column (or in the window when it is
  closed). On narrow screens, the full width minus 16px each side.
- **Bubbles** (*measured*): 15px/20px text, padding 12px 16px, radius 20px, max width 420px. Enzo's are on the left
  (`--glass-strong`), the user's on the right (`--glass-soft`). 8px between bubbles from the same side, 16px when the
  side changes. Markdown inside keeps its rules (lists, tables, code, links), restyled with the tokens; links are
  `--ink` with an underline.
- **Read**: under the user's latest bubble, a right-aligned caption "Read" once Enzo has started on it.
- **Time on hover**: hovering a bubble shows its time (caption, `--ink-3`) beside it, outside the bubble.
- **Copy and Reply**: right-click or long-press on a bubble dims and blurs the thread (`--scrim`) and shows a small
  menu beside the bubble with **Copy** and **Reply**. Clicking outside closes it. Reply puts a quote of the bubble
  above the composer; the sent message then shows a small `⌐` mark at its top-left corner, tied to the quoted bubble.
- **Pills in the thread** (solid, 40px high, 13px/500, radius 9999px, an icon or dot at the left):
  - **Needs you**: `● Needs you` when an approval card waits; it scrolls to the card.
  - **Done step**: `✓ Found the forecast` (the check in `--good`) for each finished tool step that matters to the
    user. Steps that are only plumbing fold into one quiet caption, "Used 4 tools", which opens to the list.
  - **Connect**: `Sign in to Google` and the like, when Enzo needs an account.
- **Running step**: an outlined pill (no fill, `--line` border, `--ink-3` text) with the step's words, "Reading a
  page", and a soft light sweeping across the text every 1.6 seconds. No spinners in the thread.
- **Tables** are their own glass card (radius 24px, 13px text, header row in `--ink-2`). A short comment that belongs
  to a table sits on its bottom-left corner, overlapping it by 16px.
- **Long reports** (more than about 400 words) show as a card: the title in display font, the first lines, a fade at
  the bottom. Clicking it opens the **reader**: a centered `--glass-strong` page (640px wide) over the dimmed thread,
  "Summary" at the top center, a collapse button at the top left and `•••` at the top right with Reply, Copy and
  Download.
- **Images** show as a 288×160 rounded thumbnail. Clicking opens a **lightbox**: the image large and centered, `×`
  at the top left, the file name at the top center, a white **Download** pill at the top right.
- **Approvals** (ADR 0022) are a card in the thread: the question in two-tone text and two keycap buttons, **Allow**
  and **Deny** (keycap: 8px radius, `--cell` fill, `--line` border, 13px/500).
- **Jump to the end**: scrolling up shows a 32px round `⌄` button centered above the composer.

### Composer (*measured*)
- One glass pill the width of the column, 46px high, radius 9999px, growing with the text (height animates with
  `--ease`; the radius becomes 24px once it has more than one line).
- Placeholder "Message Enzo". When the chat is empty, the placeholder rotates through three examples every 4 seconds,
  and a 44px round `↻` button to the left of the pill shows the next one.
- Inside on the right: **+** (attach a file or image) and the **microphone**. While recording, the microphone is an
  `--attention` circle. Enter sends; a round `--solid` send arrow replaces the microphone when there is text.
- `/` playbooks and `@` files keep working: their lists open above the composer as a glass menu.

### The browser lens (live browser preview, ADR 0099)
- While a browser step runs, a 4:3 frame (the column's width, radius 24px, a 1px glass border with a soft inner glow)
  shows in the thread, moving with the page: `GET /conversations/{id}/browser/preview`, asked again as soon as a picture comes (not while the tab is hidden or the chat is off screen, as in
  Settings or the Projects list; it looks at once on return, still minimized or large if it was). Two 32px round
  buttons sit inside its bottom-right corner: **Minimize** and **Stop**. The running-step pill sits under it.
- Minimized, it becomes a **46px round lens** to the left of the composer, showing the page small. When the task waits
  for the user (`card_open`, ADR 0051), the lens fills with `--attention` and shows a small white `△`. Clicking the
  lens opens the frame large over the dimmed app (up to `min(90vw, 1080px)`), with `×` at the top left and the step
  pill at the bottom right.
- The preview is look-only. Nothing typed or clicked goes to the page.

### Home (*measured*)
- A column of cards, 388px wide, 16px from the left edge, starting under the `⌂` button. Cards are `--glass`, radius
  24px, padding 16px, 12px apart. Card text is 13–15px; a card's header is a 16px icon and its name.
- Home is the only place for what Enzo keeps and does: there are no Feed, Ideas, Goals, Library or Running pages
  (ADR 0101). It is one request, `GET /home`, redrawn on `/events`.
- Bands, top to bottom; an empty band is not shown:
  1. **Set up** (only until done): a card titled in the display font, "Enzo can do more", with one wide `--cell`
     button for the next thing to connect (a model account first, then Google). Under it, **connection cards**
     (ADR 0102): "Connect **Google** so Enzo can read **your calendar** for the brief", `Connect`, `×`.
  2. **Needs you**: approvals, drafts to review, a watch or panel waiting for its yes, then **deadline cards** from
     mail (ADR 0102): a kind icon (bill, renewal, travel, invitation, delivery), the sender and subject, and
     `Remind me`, `Open`, `×`. Keycap action cards.
  3. **Today**: the daily brief: its two-tone summary and its lines.
  4. **Happened**: one card per thing Enzo did on its own since the user last looked (a reminder, a task's report,
     a watch, a helper, a playbook run). Running work is on top with the shimmer; a finished one has a check. Each
     card has a small `×` to dismiss; all are marked seen once Home has been on screen.
  5. **Suggestions**: Enzo's open ideas, one card each, with `Try` (starts a chat with it) and `Dismiss`. A
     **pattern card** (ADR 0102) reads "You ask for **the weekly sales numbers** on **Mondays**", with `Every Monday`,
     `Playbook` and `×`. When the asks show no day or time, it offers only `Playbook` and `×`.
  6. **Panels**: Goals, Ideas (the user's own), Saved (recent library files, `Add`), **Automations** (what runs on its
     own: scheduled tasks, repeating reminders, watches, panels; one line each with its next time and `•••` to
     cancel), then the panels the user asked for, in the user's order.
  7. **New panel**: "What should this panel show?" in a one-line box, with three example keycaps
     (`Packages` "what is coming and when", `Weather` "this week where I live",
     `Stocks` "the ones I follow").
- **Panels** (ADR 0101) are cards drawn from data, never code. Header: a 16px icon, the title, the time it was
  filled ("9:40") in `--ink-3`, and a `•••` menu (`Refresh`, `Edit`, `Move up`, `Move down`, `Remove`). Body: up to
  six blocks from a fixed set:
  - `summary`: two-tone text, 15/20.
  - `stat`: a 32px value, a 13px label, and an optional change with ↑ or ↓ (no red or green).
  - `list`: rows of title (15px), detail (13px `--ink-2`) and a right-hand value; 1px `--line` between rows.
  - `table`: up to 4 columns, 13px, header in `--ink-3`.
  - `bars`: up to 24 thin bars in `--ink-2`, 40px high, a label under each end.
  - `progress`: label, a 4px bar on `--cell` filled with `--ink`, and "3 of 5".
  - `tiles`: up to 4 `--cell` tiles in a row, each a 20px value over a 12px label.
  A panel that could not refresh keeps its blocks and shows one `--ink-3` line: "Could not refresh: <reason>".
  While it refreshes, the time is replaced by the shimmer.
- **New panel flow**: typing on the New panel card sends the words to Chat as "Make a panel: …". Enzo fills it once
  and answers with a **preview card** in the thread: the panel as it would look, "Refreshes daily", and
  `Add to Home`. Only that click adds it.
- **Keycap action cards**: one line, a verb in a small keycap at the start ("`Review` 2 drafts Enzo wrote"). Clicking
  does the verb.
- Clicking any card opens what it is about (the chat, the project, the setting).
- **Card states** (ADR 0102): a keycap that starts a chat turn turns the card *working* (the shimmer line replaces
  the keycap); when the turn ends it shows a check and "Done" for 30 seconds, then the card goes away. If Chat never
  starts the turn within 20 seconds (the gateway is away), the card goes back to its keycap with a note to try again.
  The app keeps these states, so closing Home (or going to Chat on a phone) and coming back keeps them.
- **Right-click or long-press** any card: the rest of Home blurs and two stacked pills appear, `Copy` and `Reply`.
  `Reply` opens Chat with the card quoted above the composer.
- On narrow screens, Home is the whole page under the top controls, and the composer stays at the bottom.

### Projects
- A plain list over the sky, in the chat column: the project name (15px), a dot before it when it has news, and `+`
  at the top to start a new one. "Temporary chat" sits at the bottom.
- Opening a project shows its thread in the chat style. A round `≡` button at the top left (where `⌂` is in Chat)
  goes back to the list.
- **First visit**: before the first project, the page shows only a centered line in 32px type, its first word in the
  display font: "**projects,** are a space for longer work: a trip, a move, a job hunt. Click + to start one."

### Search
- A centered overlay, 512px wide, over the dimmed app. A search pill at the top with a clear button.
- Results in groups, **Top hit** (one), **Messages** and **Saved** (library files). A message row keeps the
  message's side (Enzo's left, the user's right) with the match in bold, and the day and a `›` at the right.
  Clicking opens the chat at that message. If the gateway's search finds chats rather than messages, each row is a chat instead (its name and the
  matching line), until message search exists.
- A Saved file opens in the overlay. Escape there goes back to the results; a second Escape closes the search.

### Settings (*measured*)
- A centered column, 540px wide, over the sky. `×` at the top right of the window closes it.
- The first page:
  1. The user's name (24px/500) and Enzo's version (caption), with a round search button on the right.
  2. A "New version" card when an update is out, with an **Update** pill.
  3. Groups of rows. A group is one `--glass` block, radius 24px; rows are 48px high with a 16px line icon, the label
     (13px/500), and `›` at the right; hairlines between rows. The groups:
     - Accounts, Connections, Phone
     - Enzo, About you, Memories
     - Quiet hours, Spending, Images and videos
     - Code projects, Playbooks
     - Appearance, About Enzo
- **A section page**: a round `‹` back button and the title (24px/500) on one line, a one-line description in
  `--ink-2`, then its content in the same glass groups. Two-way choices are a segmented control (like the capsule,
  full width). Lists have the action as a small solid pill at the right of each row ("Connect"). Inputs are
  `--cell` pills, 40px high, with the label above in caption size. Switches are `--solid` when on. Selects use
  `appearance: none` and one chevron. Destructive actions are words in `--bad`.
- Under 768px, the column is the full width minus 16px each side; nothing else changes.

### First run
- No form wall. The app opens on Chat over the sky with three short Enzo bubbles: hello and its name, what it can
  do, and what it needs first. Under them, one solid pill, **Connect a model account**, which opens Settings →
  Accounts. Once connected, the next bubble offers **Sign in to Google**.

## 7. The logo

A new mark replaces `enzo.svg`, the app icons and the favicon. Atishay picked **Horizon** (2026-12-17) from three
drafts (`docs/design/assets/marks.png`): a ring with the lower part filled by one soft curve, like a sun on the
horizon. The mark is one color (`--ink` on the sky, white on the icon's tile). The app icon is the mark on a square
tile filled with the Day sky gradient (the Night one for a dark icon where the platform offers it).

## 8. Screen sizes

| Width | Layout |
| --- | --- |
| 1024px and up | `⌂` toggles the 388px Home column; the clock shows when it is closed; capsule `[ Chat \| Projects ]` over the chat column |
| 768px to 1023px | Home column and chat split 50/50 when `⌂` is on; otherwise chat only; no clock |
| under 768px | Capsule `[ Home \| Chat \| Projects ]`, search left of it, avatar right; one place at a time; composer and lens at the bottom, above the keyboard |

Every screen is checked at 1440×900, 768×1024 and 390×844, in light and dark.

## 9. What is deliberately left out

These are in the reference designs and are **not** part of this design, to keep it simple: the WebGL weather sky, SVG
squircle corners, panels as code the agent writes and the app runs (Enzo's panels are data, ADR 0101), a sign-in page and age gate
(Enzo runs on the user's own computer), iMessage and SMS threads, a payment card and wallet, site hosting, font
presets, 30 languages and the shared worker connection model.

## 10. Build order

Each step is its own PR, keeps every test passing (tests change with the markup), and is checked with screenshots at
the three sizes in both themes before it merges.

1. **Foundation**: `look.css` tokens, the sky, the fonts. Remove the 14 themes, 5 type styles and the 7 old font
   packages. The current layout stays, restyled with the new tokens. Appearance becomes Light, Dark, Auto.
2. **Shell**: the floating controls, capsule, `⌂` Home column and clock, search button and avatar. Remove the rail.
   Home, Chat and Projects as places (kept in the URL hash: `#home`, `#chat`, `#projects`, `#projects/<id>`).
   Settings as the narrow page with groups and section pages.
3. **Chat**: bubbles, composer, Read, time on hover, Copy and Reply, the pills, the running-step pill, tables,
   the report card and reader, the image lightbox, the `•••` menu.
4. **Home board** (ADR 0101), in three PRs:
   - 4a. `GET /home` with its bands from today's stores; the Home column drawn from it; Feed, Ideas, Goals, Library
     and Running pages removed.
   - 4b. Panels on the server: the `panels` table, `make_panel` and `show_panel`, the preview card's yes, refresh
     runs on the task runner, the endpoints.
   - 4c. Panels in the app: the seven blocks, the panel menu, the New panel card and the preview card in Chat.
   - 4d. Cards that come to you (ADR 0102): pattern, connection and deadline cards on the server; card states,
     `Reply` on a card and the Automations panel in the app.
5. **Lens and search**: the browser frame and the 46px lens; the search overlay.
6. **First run, logo and icons**: the welcome bubbles, the Projects first visit, the Horizon mark, favicon, app icons
   and the web app manifest colors.
