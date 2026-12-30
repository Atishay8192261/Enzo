# ADR 0137: A local AI's chat goes to a company only when the user says so

- **Status:** Proposed (2026-12-30). Atishay: when his local AI is down, Enzo asks him first. Scripted only; the run with
  real AI is `tests/auto/change.py --stop`.
- **Amended by:** ADR 0140 (after one yes, a company takes the job itself)
- **Amends:** ADR 0003 #4 and ADR 0010 #5 (who stands in when a model gives no answer)

## Decision

1. **Only another local model stands in for a local one.** With none, the reply is "Your local AI didn't answer.
   Start it or pick another model." and nothing goes to a company. Between companies all stays as it was.
2. **Picking another model is the yes.** It holds for this chat and this company, until the user picks again: if that
   company does not answer, now or later, no other company gets the chat. A strength ("powerful") names no company, so it
   is no yes. No new card or button: the model menu already does it in one press.
3. **It holds for all that belongs to the chat**: helpers, the one that reads, a summary, sending again, and a task, a
   watch, a panel or a workflow set in it. With nobody there, as in a scheduled task, nothing goes out; it is an outage,
   so the task tries again at its next time.
4. **Local is an address**: this computer, a private network, or a name that only a home or office network knows.
5. **One place decides**: `Router._reach` says which models a chat may go to, and every choice of a model picks from
   those. It goes by the companies that answered in the chat, which the store keeps with the chat's id; work that a chat
   asks for starts with that chat's (`create_conversation(asked_in=...)`).

## Consequences

- A chat on Auto that starts with a local model gets no company either when that model is down.
- A photo sent now, in a chat on Auto whose local models cannot see, is refused before anything is saved (ADR 0033): "…
  can't see images. Pick a model that can, or remove the image." The message stays by the message box, with its photo.
- A program on this computer that passes everything on to a company counts as local. Enzo cannot tell.
