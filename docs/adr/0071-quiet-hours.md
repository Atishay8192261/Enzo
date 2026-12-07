# ADR 0071 — Quiet hours

- **Status:** Accepted (2026-12-07). EZ-05 in `docs/research/delegation-backlog-2026-12.md` (provisionally numbered
  0064 there; 0064 to 0070 were taken on landing).
- **Spec:** §9 (background work), §10 (the apps, the Feed).
- **Builds on:** ADR 0021 (reminders and the runner's wall clock), ADR 0022 (scheduled tasks), ADR 0028 (helpers),
  ADR 0031 (watches), ADR 0032 (workflows), ADR 0051 (the Feed), ADR 0053 (the daily brief).

## Context

A watch report, a scheduled task's result or a helper finishing at 3 a.m. makes a desktop notification. OpenClaw's
automations have `activeHours`; phones have Do Not Disturb. The user wants to hear nothing at night and catch up in
the morning, without losing anything.

## Decisions

1. **A window on the user's clock** (`enzo.quiet`, `config_dir/quiet.json` next to `feed.json`): `/quiet 22:00-07:30`
   in the terminal, Accounts → Quiet hours on the web (`GET/PUT/DELETE /quiet`), `/quiet off`. 24-hour times; a window
   whose end is earlier than its start runs across midnight; equal ends are refused with a reason.
2. **What waits:** the desktop notification of everything Enzo reports on its own: scheduled task and watch reports,
   helpers and workflow runs ending, the daily brief. They still arrive in their chat and in the Feed as usual, and
   live on `/events` to any open app. The gateway gives those runners `QuietHours.gate()` (a `Notify`) instead of the
   plain notifier.
3. **What does not wait:** a reminder. The user chose its time, even inside the window (the runner keeps the plain
   notifier; tested through the gateway's own `_quiet` wiring). Cards in the middle of a task the user started (the
   browser, desktop apps) are not reports either: they keep notifying.
4. **One note when it ends:** `QuietHours` is a runner worker (`Runner.add`). Each tick (at least every 30 s, on the
   wall clock, so a Mac waking after the window still gets it) sends "While you were away: N updates. See the Feed."
   once, when updates waited and the window is over. The count lives in `quiet.json`, so a restart keeps it; while it
   waits, `next_due` is the window's end, so an otherwise idle gateway stays up for it. Turning quiet hours off drops
   the count (everything is in the Feed already) and sends no note.
5. **The user's zone:** the zone of the newest message the user typed, in any chat (`Store.last_typed`, read from the
   message's context like `_zone_of`), else this computer's. A user who flies to Tokyo is quiet at Tokyo's night from
   their first message there. Tested with a non-UTC computer zone (zone mutants hide in UTC); `local_zone()` reads
   `/etc/localtime`, not `TZ`, so the test stands in for it. `QuietHours` runs on the runner's clock (`Runner.clock`).
6. **Apps' own sounds:** the apps make no notification or bell for `/events` today (the terminal's bell rings only
   for a card in the user's own running task, #87), so nothing in them needed gating. If they ever do, the server
   should add a `notify` flag per event from the same gate.
7. **A broken `quiet.json`** means no quiet hours (logged), never a crash or a lost reminder.

## Consequences

- Nights are silent for Enzo's own reports; nothing is lost (the Feed has all of it) and one note says how much
  waited.
- **Not verified live:** macOS's notification centre (the laptop test checks a watch report at night and the morning
  note). Linux `notify-send` is the same `Notify` call, covered by the fake notifier in tests.
