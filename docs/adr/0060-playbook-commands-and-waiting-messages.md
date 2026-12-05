# ADR 0060 — Playbooks as commands, and messages that wait

- **Status:** Accepted (2026-12-05). Atishay asked for credible features from other open-source agents; these are the
  first two of the ranked list in `docs/research/agent-features-2026-12.md`.
- **Spec:** §7.2.3 (skills are followed, checks included), §10 (the apps), §12.2 (the user decides).
- **Builds on:** ADR 0039 (playbooks), ADR 0050 (user playbooks and the coach), ADR 0018 (terminal commands).

## Context

A playbook ran only when the model chose to load it with `use_skill`, so a user who knew which one they wanted had to
describe the task and hope. Hermes makes every skill a `/command`, and OpenCode has custom commands that take
arguments.

While Enzo replied, Enter was refused ("Enzo is still replying") and the text stayed in the box until the reply ended.
OpenClaw (`/queue`) and Codex let a message wait and go next.

## Decisions

1. **`/name words` runs that playbook** (built-in or the user's own). The server reads it from the message itself
   (`enzo.skills.playbook_run`): the text starts with `/`, then a playbook's exact name, then a space, a new line or
   nothing. The playbook's steps ride in the message's context part (`run_note`), so they are followed without relying
   on a `use_skill` call; the user's words stay as typed. Only the user's own messages run one.
2. **The coach treats a run as following that playbook:** a correction in the next message offers to change it
   (`last_playbook` reads the run's mark from the context part, `enzo.agent.prompt.context_part`, never from the
   user's words; memory and notes ride after that part), and a run, now or earlier, never
   counts as a repeated ask (no "make a playbook" suggestion for something that already is one).
3. **Apps.** Terminal: playbooks follow the commands in the `/` popup (`/name …`, "playbook: title"); the app's own
   commands win a name clash, and a playbook file that does not load is not offered. Web: typing `/` lists matching
   playbooks above the box; Tab or a click completes the name. Both re-read the list after each reply (a reply may
   have saved one).
4. **A message sent while Enzo replies waits** (`useChat().sendOrQueue`, one per chat), shown above the input
   ("Waiting to send"). More messages join it, separated by a blank line, and go as one message when the reply ends.
   It waits for an open approval card too: the answer may change what the user wants. ↑ (terminal) or Edit (web) takes
   it back into the box; Esc (terminal) or Send now (web) stops the reply, and it goes at once. A waiting message with
   images cannot be taken back to edit (the box holds only words); it can still be sent at once. Edit on the web puts it
   before anything typed in the box meanwhile, never over it. A waiting message stays with its chat: if the user opens
   another chat, it shows again and goes when they come back (if that reply is still being written then, it shows as
   not sent, to send again); it is never sent from a chat that is not on screen.
5. **No steering of a running step.** Codex can put a message into the model's next step mid-turn. In Enzo every user
   message starts a turn (compaction cuts, per-turn usage, the coach), and a user message between a tool result and the
   next model call is not equally safe on all four providers (Claude's thinking prefix in particular). Stop-and-send
   covers the need for now.

## Consequences

- A user runs their routine with one line, and the model gets the exact steps and the check every time.
- Typing while Enzo works never loses the words or blocks; nothing is sent unasked over an open card.
- Verified: `tests/skills/test_run.py` (name matching, the note over HTTP, the coach), terminal `Queue.test.tsx` and the
  updated `App.test.tsx`, web `App.test.tsx`; mutants of each rule caught (server 6, terminal and shared 6, web 5). Live
  with a real gateway and a mock model: in a real terminal the popup, a run whose request carried the steps, a waiting
  message going after a slow reply, ↑ taking it back with nothing sent, and Esc sending it at once (11 checks); in
  Chromium the same, with Send now going in about 0.2 s and no console errors.
