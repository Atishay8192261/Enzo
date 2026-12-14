# 0067: Web themes and typefaces

- Status: accepted
- Date: 2026-12-07

## Context

Atishay, 2026-12-07: the web app looked plain and generic ("ugly basic font"), and themes should be "more than just dark
or light, with different tones". Before this the app had one light and one dark palette that followed the system, and
the system font stack. Later that day he picked the glass "Wobble" logo and asked that the fonts and themes share its
vibe ("bubbly n deformed ... with glass finish"): the first editorial set (Paper, Night, Newsreader, ...) was replaced
by the glass look below before it shipped in a release.

## Decisions

1. **Twelve glass themes, plus two automatic choices.** Each is a tint of coloured glass, like the logo. Light: Wobble
   (pink to indigo, the logo's own), Lagoon, Mint, Peach, Lime, Lilac. Dark: Galaxy, Abyss, Aurora, Ember, Grape, Onyx.
   Each is a tinted background, a surface, a second surface, text, a muted text, a line, two accents (a gradient's two
   ends, with the soft tint and the text on them) and three glows (`--blob-1..3`). "Follow my system" picks Wobble or
   Galaxy; "Follow the day" picks Wobble by day, Grape from 17:00 and Galaxy from 22:00 until 06:00, checked every
   minute. A choice saved under a retired name (Paper, Editorial, ...) falls back to the default.
2. **Typefaces are chosen apart from the theme**, so any pair works, and all are round and soft like the blob:
   Bubble (Fredoka headlines, Nunito text; the default), Puffy (DynaPuff headlines, Nunito), Jelly (Baloo 2
   headlines, Rubik) and Orbit (wide Unbounded headlines, Rubik). Code is Recursive with its Mono and Casual axes on
   (`--mono-axes`): monospaced but rounded. A set also carries its corner radius.
3. **CSS tokens, nothing else.** Themes are `[data-theme]` blocks and typeface sets `[data-type]` blocks in
   `clients/web/src/themes.css`; `App.css` only reads tokens. The swatches and typeface cards in the panel are drawn
   by setting the same attributes on the preview itself, so a preview can never drift from the real theme.
4. **Fonts ship with the app.** `@fontsource-variable/*` packages pinned exactly at 5.3.0 (5.3.1 was a day old):
   nothing is fetched from Google or any other host at run time, so the gateway works offline and no third party
   sees a request.
5. **Readable by test, not by eye.** `appearance.test.ts` reads `themes.css` and checks WCAG contrast of at least
   4.5:1 for text, muted text and accent on every surface they meet, the text on both accents (a button's gradient
   ends), the second accent on the page (the welcome headline's gradient), text and muted text on each glow at full
   strength (the worst case: on the page a glow fades into `--bg`), and that each theme's `color-scheme` matches its
   tone (form controls and scrollbars follow). It caught Bone's first accent (4.45:1), and Abyss's and Aurora's first
   glows (muted text at 3.7–4.5:1).
6. **Dark and light follow the theme, never the system.** `apply` also sets `data-tone`; the brands' own sign-in
   buttons key on it, and a test refuses any `prefers-color-scheme` rule in `App.css`. Words on an error fill (the
   voice note's timer) use `--on-error`, contrast-checked like the rest.
7. **The header never hides a button.** Words turn into marks below 960 px,
   and if the row still does not fit (a phone, Back and a badge) it scrolls sideways: the first item's auto margin
   right-aligns it, where `justify-content: flex-end` pushed overflow off the left edge, out of reach. Checked live
   in Playwright for every typeface set from 360 to 1280 px.
8. **Kept on this device.** The choice lives in `localStorage` (`enzo.appearance`), read in a try/catch (a private
   window falls back to the default) and applied in `main.tsx` before the first paint, so there is no flash. A change keeps only the field changed, merged into
   what is stored (`remember`), and other open tabs follow it through the `storage` event, so two tabs never write
   each other's old choice back.
   It is a per-device preference, not Enzo data: the gateway never sees it.
9. **The logo is an image, not a token.** The glass mark ("Wobble", chosen 2026-12-07) is
   `clients/web/public/enzo.svg`: the header, the mark beside each reply and the tab's icon. It keeps its own
   pink-to-indigo glass on every theme (it is translucent, so it sits on light and dark alike), which is why its colours
   live in the SVG and not in `themes.css`. `docs/assets/enzo.svg` is the same file for the README;
   `docs/assets/enzo-flat.svg` is the one-colour version for print and small single-colour uses.

10. **Glass, in CSS only.** The page shows the three glows as fixed radial gradients over `--bg`; surfaces are
    `--glass` (the surface at 58–62%) with `backdrop-filter: blur() saturate()`, a white `--rim` border and a `--shine`
    highlight along the top; primary buttons and Send are the accent-to-accent-2 gradient with a top highlight; buttons
    are pills. The welcome screen shows the logo, large, drifting slowly (off under `prefers-reduced-motion`). No
    images or canvas: the glass is the browser's own blur, so it follows any theme for free.
11. **A front page and the Workbench.** An empty chat is the front page of the user's day: the date, the greeting,
    then parts that each load on their own and stay out when empty or failing — the brief (`GET /brief`, made in code),
    what waits for the user and what happened meanwhile (the feed, without marking it seen), what comes next
    (scheduled), and their desk (open goals, ideas, the latest Library files). An idea fills the message box; nothing
    is sent on its own. On windows at least 1100 px wide the app becomes the Workbench: chats on the left (the main
    chat pinned, then the 20 most recent, a temporary chat dashed) with the places the top bar holds on narrower
    screens, the conversation in the middle under its title, and a board on the right with this chat's open
    approvals, what Enzo runs everywhere (helpers at work, watches on, the next scheduled items), the files made in
    this chat and what was approved for this session. Approval cards stay in the conversation, next to what they
    are about; the board points to them. Narrower windows and phones keep the one-column layout and top bar.
    - **Front page polish (2026-12-14).** The brief card shows its headline once (the gateway's text starts with
      it, for the chat), and its "not connected" hints say "connect Google in Settings" (ADR 0074) rather than the terminal's
      `/login google` (only those hint lines: an email subject or a reminder that says `/login google` is left as
      written). The page reads its parts again when a side panel closes, so an idea dismissed or a goal closed there
      leaves the desk at once. A starter that waits for more (which article, which repository) reads "Summarize an
      article…", never a half sentence; picking it still fills the box to finish. The model menu's default reads
      "Auto" (its title says "smart routing across your connected accounts"), so a phone's header shows it whole;
      there the context meter shows only its figure (the bar stays for screen readers). The page fades out under
      the floating composer instead of showing cards through the gap around it.

## Consequences

- A new colour anywhere in the app must be a token, defined for every theme, or the contrast test cannot see it.
- Vitest cannot read CSS through `?raw` or `new URL(…, import.meta.url)`: the test reads the file with `fs` from
  `process.cwd()`.
- Bundled fonts add 28 `woff2` files to the web build; a browser loads only the subsets and faces the chosen set uses.
  Recursive's all-axes file is the largest (305 KB, Latin); it loads only when a reply shows code, from the user's own
  machine.
- `backdrop-filter` costs GPU time on every frame that scrolls under glass; checked smooth in Chromium, to be checked on
  the laptop (Safari and Chrome on macOS).

## Not done (yet)

- The terminal app keeps the terminal's own colours.
- The board does not list approvals waiting in other chats (the feed and the front page do); it is read again after
  each reply, not live.
