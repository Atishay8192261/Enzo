# ADR 0126 — A Mac stays awake while Enzo works

- **Status:** Accepted (Atishay, 2026-12-23).
- **Spec:** §9.2 (background work runs while the computer is awake).

## Context

A Mac that nobody touches goes to sleep in the middle of a long job, and the job stops until someone opens it.

## Decisions

1. **Only while a turn runs:** a reply, a helper, a repeating task, a workflow step. An open card or an idle Enzo holds
   nothing, so the Mac sleeps as usual.
2. **macOS's own `caffeinate -i -w <Enzo>`,** started and ended by Enzo. No setting is changed. When Enzo is killed,
   `-w` ends it.
3. **Nothing on screen.** `pmset -g assertions` shows it to those who look.

## Limits

- A closed lid, a low battery and Sleep in the Apple menu still put the Mac to sleep.
- Enzo looks every 5 seconds, so a job's first and last seconds are not covered exactly.
- Linux and always-on servers: nothing is held.

## Verification

`server/tests/test_awake.py`, on Linux and on GitHub's Mac. With a real model: `MONDAY.md` on the test build.
