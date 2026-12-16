# ADR 0085 — Loose ends in the brief: what has stalled, not only what is due

- **Status:** Accepted (2026-12-16).
- **Spec:** §8 (proactive work), §12.4 (outside content is data).
- **Builds on:** ADR 0053 (the daily brief, put together in code), 0023 (goals), 0036 (tracked items), 0026 (Gmail).

## Context

The brief says what is due today and soon. It does not say what has gone quiet: a goal nobody has touched in weeks,
a loan past its date, an email that has waited days. Google's Gemini agent nudges about loose ends and Hermes offers to
dismiss stale goals. Enzo already holds all of this, and reading it needs no model, so it fits the brief's rules (ADR 0053).

## Decisions

1. **A "Loose ends" section, at most 5 lines, and a count in the headline** ("2 loose ends"). Lines come in this
   order and fill the 5 from the top: goals, tracked items, mail. The cap is `LOOSE_ENDS_MAX`.
2. **Stalled goals.** An open goal whose latest recorded change (a step done, steps added, or its creation) is 14 days
   or more old (`GOAL_STALE_DAYS`). The longest-quiet first. Worded "Launch site: no progress for 16 days (close it with
   /goals if it is done)". The brief only points: closing or dropping a goal stays with the user and its evidence rules.
3. **Overdue tracked items.** An open tracked item whose due date has passed: "Drill (lent to Sam): was due Mon 1 Dec".
   Items with no date are never listed.
4. **Mail waiting on the user.** Unread inbox mail older than 3 days and newer than 14 (`MAIL_WAITING_DAYS`,
   `MAIL_FORGOTTEN_DAYS`), read through the same read-only path as the unread part, with the query
   `in:inbox is:unread older_than:3d newer_than:14d -category:promotions -category:social`. Shown as sender and subject, like
   the unread lines, plus "(waiting on you)". Nothing is ever sent or changed. It asks Gmail only for the lines still free.
5. **No Gmail, no mail part.** The waiting-mail read happens only when the unread email part could be read. When Gmail is
   not connected, the "Email" line under "Not included" already says so, and nothing is added. Any other read error is
   listed under "Not included" as "Loose ends: ...", and the goal and item lines still come.
6. **Not repeated.** A goal already under "Goals due soon" (due within 7 days or past due) is left out of loose ends,
   and so is a thread already listed under "Unread email": the waiting-mail search asks for that many more threads
   and drops the ones shown.
7. **Outside words are data.** Subjects, senders, and goal and item titles go through `shown()`: one short line, nothing
   that turns into a link or markup.
8. **Still free and deterministic.** No model call; the thresholds are module constants in `brief/compose.py`.

## Not built

- **Dismissing from the brief.** Closing a goal needs evidence (ADR 0023), so the brief points to `/goals`.
- **Snooze or per-item mute.** A listed item stays until the user acts on it or it ages out of the mail window.
- **A setting for the thresholds.** Constants until someone needs otherwise.
