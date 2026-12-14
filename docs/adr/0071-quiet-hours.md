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
   - **The end is the next instant the clock reads it,** found on the UTC timeline: on the night clocks go back an
     end inside the repeated hour happens twice, and a local comparison (which ignores the fold) once gave an end
     already past, so the runner woke every 200 ms until the second one. The window itself is read on the wall clock,
     so it holds again during the repeated hour and ends at the second one too.
   - **A note missed while asleep waits for the next window to end.** A laptop that sleeps through the morning and
     wakes inside the next night's window keeps the old count, adds that night's reports and tells all of them in
     one note at that window's end. Quiet hours never notify, whatever the note is about; the Feed already shows
     everything with its time. (Keeping each night's batch apart would need the batch's end stored and a second
     note; it buys nothing the Feed does not show.)
   - **No setting change is written over.** The zone is looked up first; from reading `quiet.json` to writing it
     nothing awaits, so `/quiet off` during a tick or a held report stays off (and the file stays readable).
   - **The launcher asks with the gateway token.** When the last app closes, `release` asks the gateway what is still
     due (reminders, watches, a held note). With `ENZO_API_TOKEN` set a bare question got a 401, read as "nothing", and
     the gateway stopped with the note unsent. The token goes only to a listener of this user
     (`launcher.listener_is_mine`): `/healthz` answers anyone.
5. **The user's zone:** the zone of the newest message the user typed, in any chat, else this computer's. "Newest"
   is by the time the message was sent (its context's `[sent …]`), among the last 20 typed messages: a reply that ends
   late saves its user message after a newer one from another chat, and save order once brought the old zone back.
   This computer's zone comes from `/etc/localtime`: a link into the zone database names it; some Linux images copy
   the file instead, and a copy is matched by its bytes against the zone database. Aliases share bytes and rules, so
   the name `zone.tab` lists wins (Europe/Dublin, not Eire: the name reaches the model), then the first in order.
   Zones merged since 2022 (Accra and Abidjan) keep identical bytes and read as one of them, with the same times. A
   copy that matches no zone reads as UTC. Tests build their own zone database, since the full one with alias files
   is on CI runners but not in every container. A user who flies to Tokyo is quiet at Tokyo's night from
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
