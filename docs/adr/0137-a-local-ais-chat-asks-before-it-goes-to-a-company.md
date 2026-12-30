# ADR 0137: A local AI's chat goes to a company only when the user says so

- **Status:** Proposed (2026-12-30). Atishay: when his local AI is down, Enzo asks him first. Scripted only; the run with
  real AI is `tests/auto/change.py --stop`.
- **Amends:** ADR 0003 #4 and ADR 0010 #5 (who stands in when a model gives no answer)

## Decision

1. **Only another local model stands in for a local one.** With none, the reply is "Your local AI didn't answer.
   Start it or pick another model." and nothing goes to a company. Between companies all stays as it was.
2. **Picking another model is the yes.** It holds for this chat and this company, until the user picks
   again. No new card or button: a card would ask the same thing that the model menu already does in one press.
3. **It holds for all that belongs to the chat**: helpers, the one that reads, a summary, sending again, and Auto when the
   local AI is not connected any more. With nobody there, as in a scheduled task, nothing goes out; it is an outage, so
   the task tries again at its next time.
4. **Local is an address**: this computer, a private network, or a name that only a home or office network knows.

## Consequences

- A chat on Auto that starts with a local model gets no company either when that model is down.
- A photo sent now, in a chat on Auto whose local model cannot see, still goes to a model that can (ADR 0033, 0136).
- A program on this computer that passes everything on to a company counts as local. Enzo cannot tell.
