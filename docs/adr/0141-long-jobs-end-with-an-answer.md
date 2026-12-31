# ADR 0141: A long job ends with an answer, not with a list of steps

- **Status:** Accepted (2026-12-30). Atishay: "Enzo should be working on the task and deliver results rather than saying
  them to ask the query again."
- **Spec:** §4.3 (a task that would loop stops at the limit and says what was tried). **Builds on** ADR 0140 (`step_up`),
  0139.

## Context

After 16 replies with steps (40 in an app or on a page) a turn ended with "Stopped after 16 steps without a final answer.
Tried: ...". The person said "go on", and the rest took a new turn.

## Decision

1. **At 16 steps a stronger model takes the job over,** when there is one (ADR 0140). It has 16 of its own.
2. **When there is none, the same model goes on to 40,** the limit that work on a screen has already.
3. **At the last limit it is asked once for its answer,** from what it has: what is done, and what is left. The tools stay in
   the prompt, so it is read from the cache, but none may be called. A limit set for a turn (a workflow step, a helper that
   reads) stays as it is and ends the same way.
4. **The list of steps is left for one case:** the model gives no words even then.
5. **A look that gives the same result twice in a row is not done a third time.** The model is told to use what it has. Only
   steps marked `reads`, and not of a screen: "press down" ten times, or a page that still loads, is no loop.

## What it costs, in AI calls

| Job | Before | After |
|---|---|---|
| up to 15 steps | the same | the same |
| 30 steps, the strongest model | 16 and no answer; after "go on" 15 more | 31 and an answer |
| 30 steps, a smaller model | 16, then the stronger one 15 | the same |
| one that never ends | 16 (40 on a screen) and a list | 41 and an answer |

## Rejected

- **No limit:** a loop would spend until the budget ends (§4.3).
- **40 for every model at once:** a small one that is stuck would keep the job from a stronger one for longer.
