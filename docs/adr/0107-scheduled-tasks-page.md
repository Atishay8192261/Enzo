# ADR 0107 — Settings > Scheduled tasks

- **Status:** Accepted (2026-12-18), Claude, at Atishay's request ("build all 15" reference-app gaps; this is gap 12,
  the reference app's Scheduled Tasks).
- **Builds on:** ADR 0053 (reminders and tasks), 0074 (Settings), R2-06 (Running now).
- **Spec:** §9.3. No spec change.

## Context

The reference app has Settings > Scheduled Tasks: a list (name, "Every Fri at 5:00 PM", open, delete) and a page per task with a
Status toggle, the schedule and "Previous runs". Enzo had reminders, tasks and the daily brief, but showed only the
next five in Home's Running now, with no way to see one task's past runs.

## Decision

1. **A Settings section, Scheduled tasks.** It lists everything `GET /scheduled` returns (soonest first): the
   words, the kind, the schedule and the next time, with a trash button.
2. **A page per item:** kind, schedule, next time, "done when" (a task's stop condition), runs so far, "Open its
   chat" (a task's own chat, else the chat it was set in) and Previous runs: the notices that arrived in its chat
   (`GET /conversations/{id}/scheduled`), this item's only (a task by its words, a reminder by its text, a brief by
   kind), newest first, at most ten, each with its day and time and how it went.
3. **Cancel asks first** ("Yes, cancel it" / "No, keep it"), as /cancel and Running now do.
4. **No pause yet.** A job's status is `active`, `done` or `cancelled` (a database check). Pausing needs a new
   status and a migration; it waits until the migrations already open (0040) are in, so the numbers don't clash.

## Consequences

- No server change. Past runs come from notices, so runs from before notices were kept don't show.
