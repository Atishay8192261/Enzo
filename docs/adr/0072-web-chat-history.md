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
   backdrop or ✕ closes it. One component (`Rail`) serves both, so the two can never drift. The drawer is modal for
   the keyboard: it takes the focus (its ✕), the page behind it is `inert`, and Esc, ✕ or the backdrop give the focus
   back to ☰. Esc in the search box clears its words first. Esc anywhere in a chat's open menu, rename or delete
   question (its Save or Delete button too) ends that and gives the focus back to the chat's ⋯; only with nothing open
   does Esc close the drawer. Picking the chat already open closes the drawer too, from the list or a search, without
   loading the chat again or adding a Back step.
5. **No dead UI.** The board column collapses when nothing waits, runs, was made or was approved for the session (it
   now counts session approvals too); Fork shows only once the chat has a message.
6. **A workflow waiting for approval opens its own step.** The card is in the step helper's chat, not the chat the run
   reports to. Each "waiting" line now names its step (`workflow_notices.step_id`, migration 0033), and the feed item
   carries that step's chat as `chat_id` while the step still waits. The front page lists it under "Waiting on you" and
   opens that chat. Two steps of a fan-out waiting at once each open their own card. Lines from before 0033 have no
   step and open the run's chat as before. A step can wait again after its first card was answered: only its newest
   line opens the step's chat, so the answered one never shows as waiting again.

## Not done

- A chat past the 500 listed is reached by search and opens, but it has no ⋯ menu until it is active again (it then
  rises into the list). The terminal's `/rename`, `/pin` and `/delete` work on it.

## Consequences

- Tests reach a place through `places.testing.ts` `place(name)`: the button itself when it is on screen, otherwise via
  the drawer, so one test works at both widths.
- Checked live in Chromium at 1440 px and 390 px (no sideways scroll on the phone), with eight seeded chats across
  months; the screenshots are in the PR.
