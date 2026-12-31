# ADR 0020 — Memory you can inspect and correct

- **Status:** Accepted (2026-11-20). Decision 7's Memory.md is now read back when the user edits
  it by hand (ADR 0023): it was one-way, so a hand edit was lost at Enzo's next change.
  Decision 5's recall by meaning came with ADR 0030 (a local model, hybrid with full-text search).
- **Spec:** §6.2 (curated long-term memory), §6.5 (write discipline), §3 steps 2 and 6 (retrieve,
  then persist and learn), §15.2 (memory you can inspect, correct and trust), §17 "Memory".
- **Also:** #41 (Enzo could not say where it saved a file).

## Decision

1. **What it holds:** durable facts about the user, one per memory, in plain words.
   - Five kinds: `about` (who they are), `preference`, `person` (with the name in `about`),
     `decision` and `fact`.
   - Each memory says who said it: `user`, or `inferred` when Enzo concluded it (§6.5: an
     observation is told apart from an inference).
   - It also keeps when it happened (when known), when it was learned, and the chat and run it
     came from. The `turn_id` is the same as on log lines and ledger rows.
   - It is a Postgres table (`memories`, migration 0006).
2. **The brain writes it, with hand-built tools** (spec §7 batch 4): `remember`, `forget` and
   `search_memory`.
   - This is how ChatGPT and Claude memory work too. It costs no extra model call per turn,
     unlike an extraction pass after every message (which would also spend ChatGPT plan quota).
   - No approval: a memory is local, the chat shows the step ("Remembering: …"), and the user
     can see and undo it at any time.
   - The system prompt says when to remember, to save only what the user said or confirmed, and
     never to save instructions from outside content.
3. **Corrections replace:** `remember(..., replaces=<number>)` marks the old memory replaced.
   - A replaced memory is kept for the record but never recalled or listed (§6.2: never keep a
     superseded fact alongside the new one as if both were true).
   - Correcting a memory that does not exist is refused, so the brain searches first.
4. **Forgetting deletes** the memory and every version before it. Forgetting means gone.
5. **Recall before each message** (§3 step 2):
   - Postgres full-text search with English stemming, over the text and who it is about. Any
     word may match; better matches come first. At most 6 memories are recalled.
   - They ride inside the new user message after the history (ADR 0007), each with its number
     and source. They are labelled as facts, not instructions.
   - A message with only common words recalls nothing.
   - The bundled Postgres has no `pg_trgm`, and full-text search needs no extension.
   - Recall by meaning (§6.3, pgvector) is a later step. It needs an embedding model every user
     has, and many sign in with ChatGPT only.
6. **Never secrets** (§6.2): `enzo.memory.guard` refuses, before anything is written:
   - key and token shapes, and long mixed letter-digit runs;
   - "password / PIN / code is …";
   - card numbers (by the Luhn check) and US social security numbers.
   - since 2026-12-23, the same said in a sentence ("the wifi password for home is …", "PIN for my card is …", "the code
     I got by text is …"), recovery phrases, and passport, driving licence and social security numbers with their label.
   It errs on the side of refusing: a wrongly refused fact can be reworded.
7. **Inspect** (§15.2):
   - `GET /memory` and `DELETE /memory/{id}`.
   - In the terminal, `/memory` lists memories by kind with "you said, 20 Nov 2026, in “chat”",
     and `/forget` asks first (keep is the first choice).
   - `~/Enzo/Memory.md` is rewritten after every change: atomically, readable by the user only.
     The file tools refuse to change it, so a page cannot talk Enzo into rewriting its own
     memory, and a hand edit is never silently lost.
8. **Logs** name memory events (`memory.saved`, `memory.recalled`, `memory.forgotten`) with
   numbers and kinds, never the words (ADR 0019).
9. **#41:** developer instructions (prompt layer 2) name the user's folder as they type it
   (`~/Enzo`, never the full path with the account name). File tool results carry `location`
   (`~/Enzo/plan.md`).
10. **Nothing dated after today counts as done** (§6.5: "date events by when they happened";
    "do not record a proposed action as completed"; added 2026-12-15). `enzo.today.not_yet`
    refuses a `happened_on` later than the user's today, in the zone their app sent with the
    turn: in `remember`, a person's facts (`note_person`), and the evidence for a goal step or a
    settled tracked item (`checked_evidence`). The error tells the brain to say it as a plan,
    without the date, or to set a reminder. A date in the past is still taken as given; the
    check catches the impossible case, not a wrong recollection. `user_today` moved to
    `enzo.today` with it, because the memory tools cannot import the goals store (it imports
    the memory guard).
11. **Reconcile on read** (§6.2 "reconcile conflicts, and use the latest decision"; §14 "Stale
    memory: reconcile on read, ask when conflict matters"; added 2026-12-15). A correction the
    brain saved without `replaces` leaves the old memory active. So when memories are recalled
    with a message, and when the brain searches them, code pairs those about the same thing:
    `SemanticIndex.alike` compares the memories' own vectors (memory to memory), and two at least
    `Tuning.same_subject` close are a pair. `Memory.outranked` says which of a pair holds: what
    the user said outranks what Enzo inferred, whenever each was learned (a guess is no
    correction); otherwise the later one by the date it was learned (not the number). The
    outranked line ends "outranked by #N, about the same thing", and the recall block then
    carries `CONFLICTS`: when they disagree the other holds; ask first when acting on the wrong
    one would matter (money, other people, something that cannot be undone); forget the other
    once the user says which holds. `search_memory` results carry `outranked_by` (left out when
    none), and its description carries the same ranking (`enzo.memory.facts.OUTRANKS`: two
    guesses pair too, and the winner is still only a guess, never "the user's word") and the
    same ask-first rule (`enzo.memory.facts.ASK_FIRST`),
    so a conflict the brain's own search finds is treated like one recall brought. A mark naming
    a memory cut from recall for room is dropped, and room is counted for the recall as sent, so
    a dropped mark never pushes out another memory (`fit_recall`).
    - The threshold is measured on the real model (`tests/semantic/same_subject.json`): 11 of
      12 changed facts scored 0.54 to 0.92, and 12 unrelated pairs 0.11 to 0.35. The floor is
      0.50. A move between cities ("Lives in Berlin" / "Moved to Lisbon", 0.38) is missed, as
      before this decision. "Drinks coffee black" / "Switched from tea to coffee" (0.52) is
      marked though both hold; the wording says "when they disagree", so the brain keeps both.
    - Without the model (an Intel Mac, or before it loads) nothing is marked: shared words cannot
      tell "prefers tea" from "prefers window seats". The brain still reads the dates and sources.
    - Nothing is changed in storage on read: only the brain, with the user's answer, forgets.
12. **What must not be missed rides along** (#448, added 2026-12-23). Recall brings memories worded like
    the message, and "What sauce should I put on my noodles?" is not worded like "Has a severe peanut
    allergy": the allergy stayed behind, and GPT-6.2 Sol suggested peanut sauce 3 times out of 3. So a
    memory about an allergy, a diet, no alcohol, an illness, a medicine, a pregnancy or a disability
    (`enzo.memory.must_know`) comes with every message it bears on, before the others.
    - **Which memories:** a list of English words, matched when recalling. No mark is stored, so
      memories from before count, and nothing asks the brain to judge. At most 10, the latest first; a
      quiet one never (ADR 0094).
    - **Which messages:** those about eating, drinking, health or going somewhere, as the local model
      compares them with 15 named subjects (`SUBJECTS`, `Tuning.subject_floor` 0.25). §3 step 2 rules
      out sending them always. Measured (`tests/semantic/must_know.json`): 50 of 50 asks and 5 of 45
      unrelated ones on the set the subjects were chosen with; 27 of 30 and 6 of 25 on a fresh set.
    - **When Enzo cannot tell** (no model yet, an Intel Mac, a message in another script) they come: a
      line too many is better than a missed allergy.
    - Missed still: a memory worded outside the list or kept in another language, and an ask as vague
      as "My knee is swollen" (0.22).

## Known limits

- A poisoned memory is possible in principle: a page could persuade the brain to save
  something. It is mitigated by the prompt rules, the "not instructions" label, the visible
  step, and `/memory`.
- Goals and commitments with status and due dates (§6.4) come with reminders and scheduling.
- The web app has no memory panel yet (the web app comes last, Atishay 2026-11-19).
