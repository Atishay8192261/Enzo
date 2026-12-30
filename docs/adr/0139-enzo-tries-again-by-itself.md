# ADR 0139: Enzo tries again by itself

- **Status:** Accepted (2026-12-30). Atishay: "Enzo, should retry it on its own. When he cannot figure it out with one step
  or the other step, he should go for another route."
- **Spec:** overrules §1.3.4 step 4 and §8.3 ("never retry in a loop", "do not retry") where this says so; the spec itself is
  not edited. **Builds on** ADR 0116 (at most once), 0119 (connectors come back), 0122 (an outage ends nothing).

## Context

One lost answer from Gmail, GitHub or a web page became "Try again in a few minutes". The person then asked again for
something a second try one moment later would have done. The official SDKs, LangGraph and Temporal all try again by default.

## Decision

1. **Three tries at most,** 1 and 4 seconds apart (`enzo.tries`), and no new one once a minute has passed since the first.
   Every kind of work uses this one rule: steps, what a card looks up first, sign-outs.
2. **What may run again is decided in one place** (`_may_run_again` in `tools/registry.py`), from what the failure says:
   - a step marked `reads`, when nobody answered, the service was in trouble (5xx, 408), or it took too long;
   - a change only when it surely never left: the connection for it could not be opened, or the sign-in could not be renewed.
3. **Never again:** a change that may have gone out (ADR 0116); a no from the user; a 4xx; a refused sign-in; "too many
   requests", which still pauses that service for 15 minutes.
4. **Nothing new to approve.** The tries belong to one step and its one yes. The step shows as running while Enzo waits.
5. **Stop ends a wait at once,** also while a card is being prepared.
6. **After the last try** the model hears how often Enzo tried and that another way is better than more of the same.

## Consequences

- A step that keeps failing takes about 5 seconds longer. One that hangs is tried a second time only within the minute.
- A failed change on a flaky network can still end in "it may have gone through: check". That is on purpose.
- "Too many requests" is not waited out inside a step, even when the service names a short wait.
