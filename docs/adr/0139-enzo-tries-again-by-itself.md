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

## AI calls

7. **The router tries again, not the SDKs** (their own retries stay off, so every try is on record and in the spending
   figures). It replaces decision 1 of ADR 0002. No answer, a timeout, "busy" and a server error get the three tries, and
   each wait is at least as long as the provider asks (`retry-after`). Asked for more than a minute, Enzo does not wait here.
8. **Only then another AI,** once, and only one the chat may go to (ADR 0135, 0136, 0137). Trying again never moves a chat.
9. **A used-up plan or an empty account** (`UsedUpError`) is asked once. So are a refused sign-in and a bad request.
10. **A reply that broke off goes on.** With words already on screen, the next call gets them and a note from Enzo to go on
    from the last character; the chat keeps one whole reply, never the note. The provider's own record of the second half
    (hidden thinking) is left out, as for a reply of another model. The same for a reply that reached its length limit; a
    step cut off there is made again, whole. At most three pieces.
11. **An error inside a reply that had begun** is known by its type, not by its HTTP status, which is 200: "overloaded" from
    Claude and a server error from OpenAI were read as mistakes in the request.

## When no AI answers for a while

12. **The turn waits, and goes on by itself.** After the quick tries and the other AI, it waits 30 seconds, then 1, 2, 5 and
    15 minutes, 15 again and again, up to a day in all, and each time asks each AI once. A provider that names a longer
    wait gets it. Steps that are done stay done, and words on screen stay and are gone on from. It adds no queue: the turn
    is the one in the saved line, so a restart goes on with it (ADR 0117), Stop ends it, and what the user sends waits.
13. **Everything that runs as a turn waits:** a message, a scheduled task (also one that runs once), a change that a watch
    saw, a mail to Enzo, a helper. It replaces ADR 0122 #1's "nothing is retried in between". Not a script (`enzo ask`),
    a test (`enzo eval`, `enzo verify`), or a helper that another turn waits for: they hear at once.
14. **Only an outage is waited out.** Not a used-up plan, a refused sign-in or a bad request. Not a local AI that is off
    either: only the user can start it, so they are told at once.
15. **First a stronger model of the same company** (`step_up`, ADR 0140), when the trouble may be that one model's: busy, or
    a server error. Not when the connection failed: the others are behind the same one.
16. **It is said once** in the chat while Enzo waits. When the answer comes after 3 minutes or more of waiting, a
    notification says so, without the chat's words: they would stay on the lock screen and in the computer's list. A task
    or a watch has its own report.
17. **After each wait the turn is read again,** as after a restart: what the user made Enzo forget meanwhile is not sent.

## Consequences

- A step that keeps failing takes about 5 seconds longer. One that hangs is tried a second time only within the minute.
- A failed change on a flaky network can still end in "it may have gone through: check". That is on purpose.
- "Too many requests" is not waited out inside a step, even when the service names a short wait.
