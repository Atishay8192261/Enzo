# ADR 0095 — Nudge controls: quiet days and "Feed only" kinds

- **Status:** Accepted (2026-12-17). R3-02, round 3, picked by Atishay 2026-12-17.
- **Spec:** §9 (proactive work), §14 (an assistant that nags).
- **Builds on:** ADR 0071 (quiet hours), ADR 0083 (phone pings).

## Context

Quiet hours (ADR 0071) silence Enzo's own reports at night. Press on the new personal agents (PCWorld, 27 Nov 2026,
on ChatGPT dots, Claude Duet and Meta Muse) describes the next complaints: weekend pings about work, and the same kind
of nudge again and again, with no setting to stop either; the only control was asking the agent in chat, and it held
back only part. Enzo's notifications come from a short, fixed list of report kinds, so both can be settings.

## Decisions

1. **Quiet days.** Besides the nightly window, whole days of the week can be quiet, in the user's zone (ADR 0071 #5):
   `days` in `quiet.json`, a list of `mon`…`sun`. Enzo is quiet when the clock is inside the window **or** on a
   quiet day. Everything ADR 0071 says about quiet still holds: reports reach the chat, the Feed and `/events`; only
   the desktop notification and the phone ping wait; reminders still notify. The "While you were away" note is sent
   at the first instant that is neither in the window nor on a quiet day, so a Friday-night window that runs into a
   quiet weekend sends one note on Monday morning, not one on Saturday morning.
   - Terminal: `/quiet days sat,sun`, `/quiet weekends` (same as `sat,sun`), `/quiet days none`. `/quiet` with no
     words shows the window, the days and the Feed-only kinds. `/quiet off` turns all three off.
   - Web: Accounts → Quiet hours gains seven day toggles.
   - Quiet days with no window are allowed.
2. **"Feed only" kinds.** Each kind of report Enzo makes on its own can be set to Feed only: it still reaches its
   chat, the Feed and `/events`, but never makes a desktop notification or a phone ping, at any hour, and is not
   counted in the "While you were away" note. The kinds, from the notification title (set in code, never outside
   words, as `phone.kind_of` already does): `brief` ("Enzo: your daily brief"), `watch` ("Enzo: watch"), `email`
   ("Enzo: email"), `helper` ("Enzo: helper"), `workflow` ("Enzo: workflow"), `task` ("Enzo: scheduled task").
   - Stored as `feed_only` in `quiet.json`, a list of those names.
   - Terminal: `/quiet feed-only watch`, `/quiet notify watch` (undo). Web: one toggle per kind, with its words.
   - **Never Feed only:** a reminder (the user chose its time) and "Enzo: waiting for you" (a helper or workflow
     needs the user's answer to go on). Unknown titles notify as today.
3. **One gate.** Both rules live in `QuietHours.gate()`, which every report already passes through, so the desktop
   and the phone (`phone.alongside`) follow them alike. No runner changes.
4. **Gateway:** `GET /quiet` returns `start`, `end`, `days`, `feed_only`; `PUT /quiet` takes any of them and keeps
   the rest; `DELETE /quiet` turns all off (ADR 0071's routes, widened). A bad day or kind name is a 422 with words.
   An older `quiet.json` without the new keys reads as no days and no Feed-only kinds.
5. **Not built:** a daily cap on notifications (which ones would it drop?), snoozing one watch or one thread (stop
   the watch instead), and learning from what the user ignores.

## Consequences

- Weekends can be silent, and a noisy kind of report can be read in the Feed without ever buzzing.
- **Not verified live:** macOS notifications and a phone on a real weekend; the laptop checklist (#72) gets a line.
