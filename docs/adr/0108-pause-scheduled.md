# ADR 0108 — Pause and resume a reminder or scheduled task

- **Status:** Accepted (2026-12-18), Claude, at Atishay's request ("build all 15" reference-app gaps; this finishes gap 12,
  the Status toggle on the reference app's Scheduled Tasks page).
- **Builds on:** ADR 0053 (reminders and tasks), 0107 (Settings > Scheduled tasks).
- **Spec:** §9.3. No spec change.

## Context

The reference app's scheduled task page has a Status toggle. ADR 0107 left it out: a job was `active`, `done` or `cancelled`
(a database check), so holding one meant cancelling it and asking Enzo to set it again.

## Decision

1. **A new status, `paused`** (migration 0042). A paused job keeps its schedule and `next_run_at`, and nothing
   claims it: every claim, the brief and Home's automations read `active` only.
2. **The app lists it.** `GET /scheduled` returns active and paused jobs, each with a `status`. Settings >
   Scheduled tasks dims a paused row and says "paused" instead of the next time. The page has Pause / Resume beside
   Cancel. Neither asks first: one press undoes the other. Running now and `/scheduled` in the terminal say
   "paused".
3. **`POST /scheduled/{id}/pause` and `/resume`** are the user's own acts in the app, like Cancel. Enzo's tools
   cannot pause or resume. Its list tool shows `paused`, so it can say so and point to Settings.
4. **Resuming skips what went by.** A repeat comes next at its next time. The times missed while paused are not
   delivered late and are not counted as runs. If that next time is past its last day, the job is done. A one-time
   reminder whose time went by comes right away, marked late.
5. **Cancel, a goal closing and a move to another machine** cancel paused jobs too, so none comes back by
   surprise.

## Consequences

- Downgrading past 0042 turns paused jobs back on rather than losing them.
- A task run already going when it is paused finishes; the next one does not start.
