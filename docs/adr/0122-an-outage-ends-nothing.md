# ADR 0122 — An outage never ends a repeating task or a watch

- **Status:** Accepted (2026-12-23), from the engineering gaps Atishay asked for the same day.
- **Amended by:** ADR 0139 #12 and #13: a run waits out the outage first; what is here holds for one longer than a day.
- **Spec:** §9.3 (scheduled tasks), §9.4 (watches), §8.3 (failures). Changes ADR 0022 #3 and ADR 0031 #4. Builds on
  ADR 0119.

## Context

A task stopped for good after 3 failed runs in a row, a watch after 5 failed checks. Neither looked at why. A night with
no internet, a provider that was down or a used-up plan limit ended every hourly task, and half an hour offline ended a
watch that checks every minute. Enzo opened before the network was up lists no Gmail or GitHub tools yet, so their
watches read "not connected" and stopped at the first check.

## Decision

1. **A run no model answered does not count**: no connection, a timeout, a provider's error, a rate or plan limit, or a
   refused or missing sign-in. It is no failure of the task and not one of its runs ("5 times" means 5 answers), also when
   it was the last one. The task goes on at its next time; nothing is retried in between (§8.3).
2. **A check nobody answered does not count**: no connection, a timeout, HTTP 5xx or 408, or a connector that is being
   tried again (ADR 0119). The watch checks again after twice its interval, then four times, at most an hour later. It
   never gives up. Its end date or number of wakes still ends it.
3. **Said once.** The first run that no model answered sends one notification; the next ones only show in the chat, until
   a run works again. A watch that nobody answered for a day says so once and stays on.
4. **Real failures still stop them**, after 3 and 5 as before, and are counted apart: an outage neither hides nor hurries
   them. A site's 404 or a missing line is real. A rate limit (429) or a refused sign-in from the watched site or service
   still stops its watches at once (§8.3).

## Consequences

- A site that is gone for good is asked once an hour until the watch ends or the person removes it.
- How long a watch has been without an answer is kept in memory: after a restart it checks soon again, and the day it
  waits before saying so starts over.
- A one-time task, or a change a watch saw, waits out the outage too (ADR 0139). Closing Enzo while a task waits still ends
  that run: only the user's own messages go on after a restart (ADR 0117).
