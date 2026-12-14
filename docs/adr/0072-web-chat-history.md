# 0072: Chat history in the web app

- Status: accepted
- Date: 2026-12-14

## Context

Atishay, 2026-12-14, after testing the web app: "no chat history ... a basic dumb feature". The wide window's rail
listed only the 20 newest chats, in one flat run, with no way to rename, pin or delete one, and the Places buttons
squeezed it. A window narrower than 1100 px (any phone, most laptops with a side panel) had no chat list at all, and
its header was a row of eleven icons that overflowed. The right-hand board took a 300 px column even when it had
nothing to show, and "Fork" was offered on a chat with nothing in it. The terminal already had all of this (`/chats`,
`/rename`, `/delete`, `/pin`).

## Decisions

1. **The whole history is reachable.** The rail asks for 50 chats (`CHATS_PAGE`) and a "Show more chats" button asks
   for 50 more each time, until a page comes back short. The gateway's list cap rose from 100 to 500 (`MAX_LISTED`):
   enough for ten clicks, still one indexed query. At 500 the button goes and the rail says "Older chats: search finds
   them." (`CHATS_MOST` mirrors the cap): the search box reaches every chat, the list stops where one call stops. No
   infinite scroll: a button is testable and never fires twice. A temporary chat that is kept joins the list at once.
2. **Grouped by day, in the user's own calendar.** Today, Yesterday, Previous 7 days, Previous 30 days, then each month
   ("October", or "October 2025" in another year), from local midnight (`groupChats`). The main chat stays on top under
   "Main chat", outside the groups.
3. **Each chat has a ⋯ menu:** Rename (inline, Esc cancels), Make main chat (the same `PUT /pin` the terminal's `/pin`
   uses; hidden on the main chat) and Delete (to the trash, as `/delete`, after an inline "Delete?" with Cancel). A
   failure says so in the row and changes nothing. Deleting the open chat opens a new one, so the screen never shows a
   chat that is gone.
4. **Narrow windows get the same rail as a drawer.** The header is ☰ (with the unread count), the logo, the model
   picker and New chat; ☰ opens the rail over the page with the history, search and the places. Picking anything, the
   backdrop or ✕ closes it. One component (`Rail`) serves both, so the two can never drift.
5. **No dead UI.** The board column collapses when nothing waits, runs, was made or was approved for the session (it
   now counts session approvals too); Fork shows only once the chat has a message.

## Consequences

- Tests reach a place through `places.testing.ts` `place(name)`: the button itself when it is on screen, otherwise via
  the drawer, so one test works at both widths.
- Checked live in Chromium at 1440 px and 390 px (no sideways scroll on the phone), with eight seeded chats across
  months; the screenshots are in the PR.
