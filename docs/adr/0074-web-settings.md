# ADR 0074 — Web settings, one section at a time

- **Status:** Accepted (2026-12-14).
- **Spec:** §10.2 (the apps).
- **Builds on:** ADR 0009 (accounts), ADR 0050 (playbooks), ADR 0055 (spending), ADR 0061 (about you), ADR 0062 (your
  own connectors), ADR 0064 (import memories), ADR 0067 (the Workbench), ADR 0071 (quiet hours).

## Context

The web app's "Accounts" panel had grown into one 4,300 px sheet holding nine unrelated sections: model accounts,
About you, Connectors, importing memories, Spending, Quiet hours, Images and videos, Code projects and Playbooks.
Most of them are not accounts. Finding Spending meant scrolling past every provider card. Each section also loaded
its data the moment the panel opened, even when the user only wanted one of them.

## Decisions

1. **The place is called Settings.** It is in the rail, the top bar and the phone drawer. The dialog is named
   "Settings".
2. **Tabs, one section at a time.** A tab row (Accounts, About you, Connectors, Memories, Spending, Quiet hours,
   Images and videos, Code projects, Playbooks) sits over the chosen section, and only that section is drawn. A
   section therefore loads only when the user opens its tab, and the panel stays short. The panel is one column: the
   title "Settings" (in line with Close) and the tab row stay put, and only the open section scrolls, so Close and
   the other tabs are always in reach. The row wraps to two lines on a wide window; on a phone it is one line that
   scrolls sideways, with a fade at its edge to show there is more. The wrapper's class is `settings-page`:
   `.settings` is the card style of the sections inside, and once gave the whole page an inset card.
3. **Keyboard as in every tab row** (WAI-ARIA tabs): the arrow keys move between tabs and wrap at the ends, Home and
   End jump to the first and last tab, and only the chosen tab is in the Tab order.
4. **It reopens where the user left it**, for the rest of the session. "Connect an account" and "Open Settings"
   (shown when nothing is connected) always land on Accounts.
5. **Wording follows the name.** The front page's brief says "connect Google in Settings", and "Open Accounts"
   becomes "Open Settings". Each section's own heading and region name are unchanged, so the terminal's words and
   the older ADRs still point to the right section.
6. **Search settings (Dec 2026, from the reference designs).** The first page's header has a mark, the title and
   version, and a round `Search settings` button. It opens a field that finds sections by name or by the words for
   what they hold ("dark" finds Appearance, "Gmail" finds Connections), each match showing the word it matched.
   Enter opens the first match; Escape or Cancel ends the search and leaves Settings open. Only names and fixed
   words are searched, so no section loads to answer it.

## Consequences

- Tests open Settings on the tab they need (`openSettings(client, tab)` in `Surfaces.test.tsx`).
- A new settings section needs a tab name in `SETTINGS_TABS` and an entry in App's `section` map. TypeScript
  refuses a tab with no section.
- Older ADRs and the status list say "web Accounts → X". That is now "Settings → X"; the laptop test guide uses the
  new words.
