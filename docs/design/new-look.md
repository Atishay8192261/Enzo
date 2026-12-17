# Enzo's new look

Status: draft for Atishay's OK (2026-12-17). Decision record: ADR 0100.

This is the design for the web app (`clients/web`). It replaces the current look completely: the layout, the
colors, the type, the themes and the logo. It takes its inspiration from the Hark workspace that Atishay shared
(two reference documents, kept outside the repo). We take Hark's ideas: the calm single-thread layout, the sky behind
everything, the frosted glass, the three-mode capsule and the very small number of controls. We do not take Hark's
name, logo, paid fonts, code or image files. Everything here is Enzo's own, built from scratch.

The first rule of this design is **simple**. When a choice comes up, the answer with fewer controls, fewer options
and fewer screens wins. The current app grew too many places (a chat list, eight links, 14 color themes, 5 type
styles, a header full of buttons). The new app has three places and a settings page.

## 1. The shape of the app

```
 ┌───────────────────────────────────────────────────────────────┐
 │ (⌕)            [ Home | Chat | Projects ]                 (AJ) │  top bar, floats on the sky
 │                                                               │
 │   Home column (when open)      Chat                           │
 │   ┌──────────────┐             ┌───────────────────────────┐  │
 │   │ Today        │             │ Enzo bubble               │  │
 │   │ Needs you    │             │                 You bubble│  │
 │   │ Running now  │             │                    ✓ Read │  │
 │   │ …            │             │                           │  │
 │   └──────────────┘             │ ( ◉ )( Message Enzo   + 🎤)│  │
 │                                └───────────────────────────┘  │
 └───────────────────────────────────────────────────────────────┘
                     the sky fills the whole window
```

- **No chat list.** There is no sidebar of old chats. The **Chat** tab is Enzo's main chat: one thread that keeps
  going. Everything Enzo does in the background reports there or on Home.
- **Three modes** in one centered capsule: **Home**, **Chat**, **Projects**.
  - **Home**: what Enzo wants you to see now, as cards.
  - **Chat**: the main chat.
  - **Projects**: every other chat. Each one is a project with its own thread.
- **Top left:** a search button. On wide screens, there is also a button that opens and closes the Home column next
  to the chat.
- **Top right:** a round avatar with the user's initials. It opens a small menu: Settings, Appearance (Light, Dark,
  Auto), What's new (shown only when an update is out) and Usage.
- **Settings** is one full page over the sky, with a section list on the left and the section on the right. It is not
  a side panel.

### Where everything goes

| Today | New place |
| --- | --- |
| Chat list in the left rail, "New chat", search chats | **Projects** (list, "New project", search) |
| Main chat | **Chat** |
| Temporary chat | **Projects** → "Temporary" (a project that is not kept) |
| Feed | **Home** cards (each item a card; unread count on the Home tab as a dot) |
| Ideas, Goals, Running now | **Home** cards |
| Daily brief (front page) | **Home**, first card |
| Library | **Projects** → "Saved" section below the project list |
| Look (themes, type, persona) | Avatar menu → Appearance (Light, Dark, Auto). Name and personality → Settings → **Enzo** |
| Settings tabs | Settings page sections (same sections, same order, Connectors and Logins joined as **Connections**) |
| Model picker, context meter, Fork, Export, Back | The chat's **•••** menu, top right of the thread |
| Update banner | A dot on the avatar and "What's new" in its menu |
| Face (mood) | Dropped from the header. The new mark (section 7) is the only Enzo picture. Decision 4 in ADR 0100 |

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
| `--solid` | `#f5f5f7` | `#1d1d1f` | filled pills (the selected tab, main buttons) |
| `--on-solid` | `#1d1d1f` | `#f9f9fa` | text on `--solid` |
| `--line` | `rgb(245 245 247 / .14)` | `rgb(29 29 31 / .12)` | hairlines around glass |
| `--line-2` | `rgb(245 245 247 / .07)` | `rgb(29 29 31 / .06)` | separators inside a card |
| `--glass` | `rgb(29 29 31 / .62)` | `rgb(255 255 255 / .62)` | top bar capsule, composer, cards |
| `--glass-strong` | `rgb(29 29 31 / .88)` | `rgb(255 255 255 / .96)` | Enzo's bubbles, menus, settings page |
| `--glass-soft` | `rgb(29 29 31 / .30)` | `rgb(255 255 255 / .32)` | the user's bubbles |
| `--cell` | `rgb(255 255 255 / .06)` | `rgb(255 255 255 / .6)` | tiles inside a card |
| `--scrim` | `rgb(0 0 0 / .32)` | `rgb(29 29 31 / .18)` | behind menus and dialogs |
| `--attention` | `#ff5a1f` | `#e84a0c` | "needs you": the lens ring, the dictation button while recording |
| `--good` | `#8fe3a8` | `#0f8a4c` | done, connected |
| `--bad` | `#ff7a7a` | `#c93a3a` | failed, errors |

Rules:

- Glass is `background: var(--glass…)` plus `backdrop-filter: blur(40px) saturate(1.4)` and a 1px `--line` border.
  Where `backdrop-filter` is not supported, the same color at full opacity of the `-strong` variant is used.
- **Cards do not use color.** No green or red badges, no colored icons. Up and down are arrows, done is a check, a
  problem is words. The only colors in the app are the sky, `--attention` (something needs you) and `--bad` (it
  failed).
- Shadows: one only, `--lift: 0 8px 40px rgb(29 29 31 / .12)`, for things that float (menus, the lens, dialogs).

## 3. The sky

Behind every screen sits the sky: a fixed full-window layer (`<div class="sky">`, `z-index: -1`).

- Version 1 is a **CSS gradient**, no WebGL. It has four looks, picked by the local hour, and cross-fades over 2
  seconds when it changes:

  | Look | Hours | Top → bottom | Theme it pairs with |
  | --- | --- | --- | --- |
  | Dawn | 5–8 | `#5b6a9c → #a7a3c9 → #f0c3b0` | light |
  | Day | 8–17 | `#4f7bb3 → #8fb2d8 → #dce7f2` | light |
  | Sunset | 17–20 | `#4d5a8b → #7c8bb8 → #e8a8a8 → #f1a094` | light |
  | Night | 20–5 | `#141a35 → #1b2447 → #29355c → #374369` | dark |

- With Auto, the theme follows the look (Night is dark, the rest are light). With Light or Dark picked, the sky is
  fixed at Day or Night.
- A soft, slow cloud veil (two blurred radial gradients drifting over 120 seconds) is added on top. It stops when the
  user asks for reduced motion.
- A WebGL sky with weather is **not** part of this work. It can come later if the CSS sky feels flat.

## 4. Type

One set of fonts, no switcher. All three are open-licensed and bundled with fontsource, so nothing loads from the
internet:

| Token | Font | Weights | Used for |
| --- | --- | --- | --- |
| `--font-display` | Newsreader | 500, 300 italic | Home's greeting, card titles, project names, Settings section titles, the onboarding lines |
| `--font-ui` | Inter (variable) | 400, 500, 600; `font-variant-numeric: tabular-nums` | everything else |
| `--font-mono` | JetBrains Mono | 400, 500 | code, file paths, numbers in tables |

Scale (line height is 1.3 times the size, rounded):

| Name | Size | Font |
| --- | --- | --- |
| `display` | 40px (28px under 600px wide) | display 500 |
| `title` | 24px | display 500 |
| `subtitle` | 20px | ui 500 |
| `body` | 15px, line height 20px in bubbles | ui 400 |
| `small` | 13px | ui 400 |
| `caption` | 12px | ui 400, `--ink-2` |
| `mono` | 13px | mono 400 |

**Two-tone sentences.** A card's summary line shows the key words in `--ink` and the filler words in `--ink-2`, for
example "**3 things** need you today, **the dentist** moved to **4:30**." This is how Home stays readable without
color or bold.

## 5. Space, shape and motion

- Spacing steps: 4, 8, 12, 16, 20, 24, 32, 48, 64px. Nothing else.
- Radius: 12px (tiles, inputs), 20px (cards), 24px (bubbles, composer), 9999px (pills, capsule, avatar, lens).
  Plain `border-radius`, no SVG squircles.
- Edges fade instead of cutting: the chat thread and the Home column use a `mask-image` linear gradient of 48px at the
  top and bottom, so text fades under the top bar and the composer.
- Motion has one easing, `--ease: cubic-bezier(.3, .7, .35, 1)`, and three durations: 120ms (press), 240ms (enter,
  exit, hover), 800ms (theme and sky changes). Pressed buttons scale to .97. New bubbles and cards come in from 8px
  below with a 4px blur that clears. Everything is turned off under `prefers-reduced-motion: reduce`.
- Working states use a **shimmer pill**: a pill with the step's words ("Reading a page") and a soft light sweeping
  across every 1.6 seconds. No spinners in the thread.

## 6. The pieces

### Top bar
- Height 64px, transparent, floating over the sky. Three slots: left icon buttons (40px circles, glass), the
  capsule in the middle, the avatar on the right (40px circle, `--solid` with `--on-solid` initials).
- **Capsule**: glass, 44px high, 2px padding. Each tab is text, 0 20px padding. The selected tab is a `--solid` pill.
  A tab with something new shows a 6px dot after its label (Home: unread feed items; Projects: a project finished in
  the background).

### Chat thread
- Column max width 680px, centered in the chat area.
- **Enzo's bubble**: `--glass-strong`, radius 24px, padding 14px 16px, max width `min(85%, 560px)`, left.
  Markdown inside keeps its current rules (tables, code, links), restyled with the tokens.
- **The user's bubble**: `--glass-soft`, same shape, right.
- **Read**: under the user's latest bubble, right-aligned caption "Read" once Enzo has started on it.
- **Time on hover**: hovering a bubble shows its time (caption, `--ink-3`) beside it. No hover toolbar.
- **Copy and Reply**: right-click or long-press on a bubble blurs the thread (`--scrim` + blur) and shows two stacked
  pills, **Copy** and **Reply**. Clicking outside closes it. Reply quotes the bubble in the composer.
- **Steps** (tool calls): the running step is a shimmer pill. Done steps fold into one quiet line, "Used 4 tools",
  which opens to the list.
- **Cards and tables** keep their content and get the glass card style. A table is its own card. A short comment that
  belongs to it sits on its bottom-left corner, overlapping it by 16px.
- **Long reports** (more than about 400 words) show as a summary card: title in display font, the first lines, a fade
  at the bottom and **Open**. Open shows the full report in a reader over the sky with Copy, Download and Close.
- **Approvals** (ADR 0022 cards) are a card with the question in two-tone text and two keycap buttons, **Allow** and
  **Deny** (keycap: 8px radius, `--cell` fill, `--line` border, 500 weight). When a project waits on an approval, the
  Projects tab shows the attention dot.
- **Jump to the end**: scrolling up shows a round `⌄` button above the composer.

### Composer
- One glass pill, min height 48px, radius 24px, grows with the text (height animates with `--ease`).
- Placeholder "Message Enzo". When the chat is empty, the placeholder rotates through three examples every 4 seconds,
  with a small ↺ button to show the next one.
- Inside on the right: **+** (attach a file, image or photo) and the **microphone**. While recording, the microphone
  becomes an `--attention` circle. Send is Enter; a round `--solid` send button appears only when there is text.
- `/` playbooks and `@` files keep working: their lists open above the composer as a glass menu.

### The browser lens (live browser preview, ADR 0099)
- While a browser step runs, a 4:3 preview frame (max 512px wide, radius 20px, glass border) shows in the thread,
  refreshed from `GET /conversations/{id}/browser/preview` every 2 seconds. Under it: the site name, **Minimize** and
  **Stop**.
- Minimized, it becomes a **46px round lens** to the left of the composer, showing the page small. When the task
  waits for the user (an approval card is open, `card_open` from ADR 0051), the lens gets an `--attention` ring and a
  soft glow. Clicking the lens opens the frame again, larger (up to `min(90vw, 1080px)`).
- The preview is look-only. Nothing typed or clicked goes to the page.

### Home
- A column of cards, newest and most urgent first, in this order:
  1. **Today**: the greeting in display font ("Good morning, Atishay"), the date, and the daily brief as a two-tone
     summary with its lines below.
  2. **Needs you**: approvals and questions waiting, each a card with keycap buttons.
  3. **Running now**: background work, each a line with a shimmer while working and a check when done.
  4. **Feed**: what arrived (emails Enzo handled, reminders, finished playbooks), one card each.
  5. **Ideas** and **Goals**: one card each, the list inside.
  6. **Set up** (only until done): connect a model account, connect Google, set the phone. Each a keycap action card.
- On wide screens, Home is a 380px column on the left of the chat, opened and closed by the top-left button. On
  narrow screens, Home is a full page.
- Clicking a card opens what it is about (the chat, the project, the setting).

### Projects
- A list of projects: name in display font, the last line in `--ink-2`, the time on the right, and a dot when it has
  news. **New project** at the top, search above it. "Temporary" at the bottom.
- Opening a project shows its thread in the chat style with a back arrow and its name in the top bar's middle. The
  capsule stays.
- Below the list, **Saved**: the library (files and reports Enzo saved).

### Settings
- Full page, glass, max width 960px, centered, over the sky. Left: section list. Right: the section. Under 768px the
  list is its own page and a section opens on top with a back arrow.
- Sections, in order: Accounts, Connections, Enzo (name and personality), About you, Memories, Phone, Quiet hours,
  Spending, Images and videos, Code projects, Playbooks, Appearance, About Enzo.
- Each row is a 56px line: label on the left, value or switch on the right, hairline between. Switches are
  `--solid` when on. Selects use `appearance: none` and one chevron.

### First run
- No form wall. The app opens on Chat over the sky with three short Enzo bubbles: hello and its name, what it can do,
  and what it needs first. Under them, one keycap card, **Connect a model account**, which opens Settings → Accounts.
  Once connected, a second card offers **Connect Google**.
- The first time the user opens Projects, a short page in the display font explains what a project is, with one
  **New project** button.

## 7. The logo

A new mark replaces `enzo.svg`, the app icons and the favicon. The mark has to work at 16px, look calm next to the
sky, and not look like any other product's mark. Three directions, to pick from in the PR:

1. **Horizon**: a circle cut by one soft curved line, like a sun on the horizon. Fits the sky.
2. **Lowercase e**: a single lowercase "e" in Newsreader italic, inside a round pill.
3. **Orbit**: a small filled dot with one thin ring around it, slightly tilted.

The mark is one color (`--ink` on the sky, white on the icon's tile). The app icon is the mark on a square tile filled
with the Day sky gradient.

## 8. Screen sizes

| Width | Layout |
| --- | --- |
| 1024px and up | Top bar; Home column (380px) can sit beside the chat; Settings has its list beside the section |
| 768px to 1023px | Home and Chat split 50/50 when Home is open; otherwise chat only |
| under 768px | One thing at a time: Home, Chat or Projects is the whole page. The capsule stays in the top bar. The lens and composer stay at the bottom, above the keyboard |

Every screen is checked at 1440×900, 768×1024 and 390×844, in light and dark.

## 9. What is deliberately left out

These are in the Hark documents and are **not** part of this design, to keep it simple: the WebGL weather sky, SVG
squircle corners, generated widget panels (code the agent writes and the app runs), iMessage and SMS threads, a
payment card, site hosting, font presets, 30 languages and the shared worker connection model.

## 10. Build order

Each step is its own PR, keeps every test passing (tests change with the markup), and is checked with screenshots at
the three sizes in both themes before it merges.

1. **Foundation**: `look.css` tokens, the sky, the fonts. Remove the 14 themes, 5 type styles and the 7 old font
   packages. The current layout stays, restyled with the new tokens. Appearance becomes Light, Dark, Auto.
2. **Shell**: top bar with capsule, search and avatar menu. Remove the rail. Home, Chat and Projects as three modes
   (kept in the URL hash: `#home`, `#chat`, `#projects/<id>`). Settings as a full page.
3. **Chat**: bubbles, composer, Read, time on hover, Copy and Reply, steps as shimmer pill and folded line, summary
   card and reader, the ••• menu.
4. **Home**: the card column and its order, two-tone summaries, keycap cards, the Home dot.
5. **Lens**: the browser preview frame and the 46px lens with the attention ring.
6. **First run, logo and icons**: the welcome bubbles, the Projects explainer, the new mark, favicon, app icons and the
   web app manifest colors.
