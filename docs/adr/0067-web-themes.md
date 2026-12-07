# 0067: Web themes and typefaces

- Status: accepted
- Date: 2026-12-07

## Context

Atishay, 2026-12-07: the web app looked plain and generic ("ugly basic font"), and themes should be "more than just dark
or light, with different tones". Before this the app had one light and one dark palette that followed the system, and
the system font stack.

## Decisions

1. **Twelve themes in toned pairs, plus two automatic choices.** Light: Paper, Linen, Sage, Rose, Mist, Bone. Dark:
   Plum, Night, Graphite, Forest, Ocean, Ink. Each is a tinted background, a surface, a second surface, text, a muted
   text, a line and one accent (with its soft tint and the text on it). "Follow my system" picks Paper or Night;
   "Follow the day" picks Paper by day, Plum from 17:00 and Night from 22:00 until 06:00, checked every minute.
2. **Typefaces are chosen apart from the theme**, so any pair works: Editorial (Newsreader headlines, Instrument
   Sans text), Modern (Geist, Geist Mono for details), Technical (Archivo, JetBrains Mono labels) and Soft (Fraunces
   headlines, Hanken Grotesk text). A set also carries its corner radius and how labels are set (case, tracking).
3. **CSS tokens, nothing else.** Themes are `[data-theme]` blocks and typeface sets `[data-type]` blocks in
   `clients/web/src/themes.css`; `App.css` only reads tokens. The swatches and typeface cards in the panel are drawn
   by setting the same attributes on the preview itself, so a preview can never drift from the real theme.
4. **Fonts ship with the app.** `@fontsource-variable/*` packages pinned exactly at 5.3.0 (5.3.1 was a day old):
   nothing is fetched from Google or any other host at run time, so the gateway works offline and no third party
   sees a request.
5. **Readable by test, not by eye.** `appearance.test.ts` reads `themes.css` and checks WCAG contrast of at least
   4.5:1 for text, muted text and accent on every surface they meet, the text on the accent, and that each theme's
   `color-scheme` matches its tone (form controls and scrollbars follow). It caught Bone's first accent (4.45:1).
6. **Dark and light follow the theme, never the system.** `apply` also sets `data-tone`; the brands' own sign-in
   buttons key on it, and a test refuses any `prefers-color-scheme` rule in `App.css`. Words on an error fill (the
   voice note's timer) use `--on-error`, contrast-checked like the rest.
7. **The header never hides a button.** Words turn into marks below 960 px (1100 px for Technical's wider capitals),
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

## Consequences

- A new colour anywhere in the app must be a token, defined for every theme, or the contrast test cannot see it.
- Vitest cannot read CSS through `?raw` or `new URL(…, import.meta.url)`: the test reads the file with `fs` from
  `process.cwd()`.
- Bundled fonts add 30 `woff2` files (780 KB) to the web build; a browser loads only the subsets and faces the
  chosen set uses.

## Not done (yet)

- The terminal app keeps the terminal's own colours.
- The new home page ("Morning edition") and the three-pane chat layout come next, on these tokens.
