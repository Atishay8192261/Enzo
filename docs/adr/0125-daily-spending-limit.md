# ADR 0125 — Enzo pauses and asks at a daily spending limit

- **Status:** Accepted (Atishay, 2026-12-23: a limit where Enzo pauses and asks).
- **Spec:** §1.3.5 (cost), §12.3 (what waits for a yes). Beside ADR 0045 (images and videos keep their own limit) and
  ADR 0055 (what was spent).

## Context

Nothing stopped a long job, a helper or a repeating task from spending all night on the user's own key.

## Decisions

1. **$5 a day to start.** Changed in Settings, Spending, or with `/usage limit <dollars>` or `off`. Kept in
   `spending.json` in the config folder. A damaged file means the default, never "no limit".
2. **The look comes before every call to a model in a turn.** Chats, helpers, repeating tasks, watches and workflow
   steps all run as turns, so there is one place.
3. **It asks on a normal card,** written by code, never by a model: it shows in both apps, notifies, survives a restart
   and reads as "waiting" on a helper or a task. All finished steps are saved before it. Enzo keeps each question with
   its figures: a model that makes the call itself is told there is no such tool, and a yes adds only what was kept, once.
4. **A yes allows the same amount again, today only.** A no ends the turn with plain words and no call to a model. The
   next message asks anew.
5. **Only money counts:** calls on the user's own keys, at published prices, since this computer's midnight.

## Limits

- A ChatGPT sign-in has no price per call, so it never reaches the limit. The settings say so.
- A call on a key with no published price is not counted: its cost is unknown.
- The call that crosses the limit is finished. Several helpers at once can each cross it by one call.
- Small calls outside a turn (a chat's title, ideas) count, but do not wait for the card.
- Raising the limit does not answer a card that is already open: the user still presses yes.

## Verification

`server/tests/agent/test_spending_limit.py`. With a real model: `MONDAY.md` on the test build.
