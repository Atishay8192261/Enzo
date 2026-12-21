# ADR 0091 — Running now

- **Status:** Accepted (2026-12-17).
- **Spec:** §9.3 (scheduled tasks), §9.5 (helpers), §9.6 (workflows).
- **Builds on:** ADR 0028 (helpers), 0053 (reminders and scheduled tasks), 0067 #11 (the Workbench's live board), 0068 (workflows).
- **Backlog:** R2-06 "Running now".

## Context

ChatGPT and Gemini show one activity view. Enzo has `/helpers`, `/runs` and `/scheduled` in the terminal, each separate, and the
web app has no view of workflow runs at all. What exists today:

- **SDK.** `helpers()` and `stopHelper(id)`, `workflowRuns(limit)` and `stopWorkflowRun(id)`, `scheduled()` and
  `cancelScheduled(id)`. They are the calls `/helpers stop`, `/workflows stop` and `/cancel` use.
- **Terminal.** `/stophelper` and `/stoprun` stop on the pick, with no second question. `/cancel` removes a reminder or task
  only after "Cancel this?", whose first choice is "No, keep it".
- **Web.** The Workbench board's "Running" tile (ADR 0067 #11) lists helpers at work, watches and the next 3 scheduled items.
  It shows no workflow runs, has no Stop or Cancel, and exists only on wide windows (the board is not drawn on narrow ones).

## Decisions

1. **No new endpoint, no new store.** The view reads the three lists above and calls the stop and cancel calls above.
2. **Shared wording in `@enzo/chat` (`running.ts`).** `runningNow({ helpers, runs, scheduled }, now)` returns one list: helpers at
   work (working or waiting), then runs at work, then at most 5 scheduled items (`SCHEDULED_SHOWN`). Each line has a title, a
   detail ("helper · for 5 minutes", "workflow · 1 of 3 steps done · for 2 minutes", "reminder · due Mon 21 Dec 09:00"), and
   its action: Stop for a helper or run, Cancel for a scheduled item. A helper or run that waits for an approval reads "needs
   you". `NOTHING_RUNNING` is "Nothing is running." Finished helpers and runs are left out. `RunningClient` names the six SDK
   calls, so a client that cannot make them does not compile.
3. **Terminal `/running`.** A picker, "Running now: pick one to stop or cancel". Picking a line runs the command that kind already
   has: `/stophelper`, `/stoprun`, `/cancel`. So a helper or run stops on the pick, as it does today, and a scheduled item asks
   first, as `/cancel` does. With nothing to show it replies "Nothing is running."
4. **Web "Running now" panel.** A place beside Goals and Ideas that opens a side panel, so it works on narrow windows too (the
   board does not). Stop and Cancel call the SDK, then the lists are read again. A scheduled item asks "Yes, cancel “…”" or "No,
   keep it" first, matching the terminal. A failed call shows "Couldn't stop it: …".
5. **The board's tile stays as it is.** It also lists watches, which this view leaves out (watches have their own `/watches`
   and `/cancel w<n>`). Merging the two would change a view that works; the panel is the full list with actions.

## Not built

- **Watches in the list.** They run on a schedule of their own and are not "work in progress"; `/watches` still lists them.
- **Live updates.** The panel reads when opened and after each action; `/running` reads when run. No new event.
- **Stop all.** One at a time, as everywhere else.
