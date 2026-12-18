# ADR 0100 — A new look for the web app: three modes over a sky

- **Status:** Accepted (2026-12-18, Atishay: "The scene and docs both are good"); proposed (2026-12-17), Claude, at Atishay's request ("a complete revamp of the UI, even the logo…
  keep it as simple as the reference app's UI/UX and don't overcomplicate it"). Supersedes the visual parts of ADR 0074 (settings
  layout), the theme and type presets of the Look panel, and Codex's reference-app brief (removed from the repository on 2026-12-18),
  which kept Enzo's old layout, type and colors.
- **Design:** `docs/design/new-look.md`.
- **Spec:** §9 (clients), §10.1 (seeing background work). No server change.

## Context

The web app grew one place at a time: a chat list, eight links, a header of buttons, 14 color themes and 5 type
styles. Atishay does not like the result and asked for a full revamp in the spirit of the reference workspace (two
reference documents and 54 screenshots): calm, one thread, a sky behind glass, very few controls. Codex's first pass
kept Enzo's old layout and changed the details, so the app still did not look or feel like what Atishay wanted.

## Decision

1. **Three modes and a settings page.** A centered capsule switches between Home, Chat (the main chat) and Projects
   (every other chat). There is no chat list. The avatar opens Settings, a narrow page of grouped rows. Every
   feature keeps a place (the table in the design's section 1).
2. **One theme system:** Light, Dark and Auto, over a CSS sky that follows the hour. The 14 themes and 5 type styles
   are removed. A saved old choice becomes Auto.
3. **One font set,** bundled (no network): Newsreader for display, Inter for the interface, JetBrains Mono for code.
4. **A new mark, Horizon** (a sun on the horizon), replaces the current logo and the mood face in the header. The
   persona's name and personality stay (Settings → Enzo); only the face picture goes.
5. **Inspiration, not copying.** We take the reference app's ideas. We do not use its name, logo, fonts, code or image files.
6. **Built in six steps** (design section 10), each a PR that keeps the tests green and is checked by screenshots at
   1440, 768 and 390 pixels wide, in light and dark.
7. **Tablets split too (Dec 2026).** From 768 to 1023 pixels the window has the wide layout: an open Home takes the
   left half and the chat the right half, as the reference app's tablet split. The clock stays hidden there (no room), and the
   chat's `•••` sits below Search and Settings. Below 768 pixels the phone layout is unchanged.

## Consequences

- The web tests that look for the rail, the side panels and the theme list change with the markup. Behavior tests
  (sending, approvals, files, playbooks) keep their meaning.
- Codex pauses visual changes to `clients/web` while this lands (#129). Backend contracts it needs already exist
  (ADR 0051 `card_open`, ADR 0099 preview).
- Left out on purpose: a WebGL weather sky, SVG squircles, agent-written widgets, texting threads, payment cards. Any
  of them needs its own ADR.
