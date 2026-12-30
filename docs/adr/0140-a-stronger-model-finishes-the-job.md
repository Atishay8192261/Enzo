# ADR 0140: A job a model can't do goes to a stronger one by itself

- **Status:** Proposed (2026-12-30). Atishay: "Enzo should automatically switch to a better model if a smaller model
  cannot do that task", and not tell the user about it. Scripted only; the run with real AI is
  `tests/auto/change.py --weak`.
- **Amends:** ADR 0133 #4 and #7, ADR 0137 #1 and its consequences
- **Spec:** §1.3.3, §1.3.4, §1.3.6

## Context

Only a laptop job on Auto went up when it failed (ADR 0133). For every other job, and for a model the user picked, Enzo
ended with the weak model's "I could not", and named a stronger one for the user to choose.

## Decision

1. **One place moves a job up:** `step_up(ask, turn, why)` in `agent/loop.py`. Whoever finds that a job is not done calls
   it. It gives the job to the next model and the turn goes on, or it says that none is left.
2. **When**, by what happened and never by what the model says of itself:
   - 3 steps in a row failed (`routing.trouble`), or the reply ends the turn right after a failed step;
   - no usable answer: an empty reply, no steps left, or no model that answers or sees the photo.
   A step that failed because the user said no, or that was cut off, does not count. Of reading, only a call with wrong
   arguments or of a tool that is not there counts, until something works.
3. **Where to:** `Router.next_up`. The nearest stronger model of the same company, or its recommended one of the same
   strength; one step at a time, none twice. After a local model a stronger local one comes first, then a company's.
4. **The user's pick stays the chat's model.** Only that job goes up; the next message starts on the usual one. The
   ledger says which model it stood in for (`fallback_from`).
5. **It goes on from where the job stands,** with the whole chat (ADR 0136). Steps that are done stay done, every card asks
   as before, and a step that may have gone through asks again (ADR 0116). The words of the one that gave up are taken
   away on the screen (the event `unsaid`) and not kept. When the stronger model gives no answer, the one before goes on.
6. **From a local AI to a company Enzo asks one time** (`agent/leaving.py`), on an ordinary card: "When your local AI can't
   do a job, may a connected company's AI do it?" The answer holds for every chat and is kept in `local-ai.json`; Settings,
   Accounts changes it. On a no only local models are asked. No model can ask it, answer it or read it.
7. **A task asks like the chat does**, with a card that waits. A helper that the chat waits for has no card (ADR 0134), so
   without a yes its job stays local.

## Consequences

- "Your local AI didn't answer" and "can't see images" (ADR 0137) show only after a no, or when nothing else is connected.
- "Y is stronger: choose Auto" (ADR 0133 #7) is gone.
- A job that fails for a reason no model can mend, like a program that is not installed, costs one more model's try.
- The terminal has the question but not the switch: it is in the web app's settings.
