# ADR 0121 — Allergies, diet and lasting wishes come with every message

- **Status:** Accepted (2026-12-23), after a real model suggested peanut sauce to someone whose allergy Enzo had
  saved (#448).
- **Spec:** §3 step 2 (what rides with a message), §6.2 (memory), §12.5 (what is shared). Changes ADR 0040 and 0094 in
  part (below).

## Context

Recall sends the memories whose words are close to a message (ADR 0030). "What sauce should I put on my noodles?" is
not close to "badly allergic to peanuts": 0 memories were sent, and GPT Sol said peanut-lime sauce 3 times out of 3. A
looser match (#439) still missed it. A fact that can hurt someone must not depend on whether words look alike.

## Decisions

1. **A memory says why it always comes along.** `memories.always` is `safety` (an allergy, a medical need, medicine, a
   disability or access need), `diet`, `self` (language, how to address them), `manner` (a lasting wish about answers),
   `off` (the user took it off), or empty: only when a message is about it. `person_facts.safety` says the same of what
   the people in the user's life cannot eat or take, or need. Migration 0047 adds both.
2. **Decided when it is saved, never per message.** The brain sets it in `remember` and `note_person`. A fixed check of
   the words (`enzo.memory.always`) catches what it missed, lines typed in `Memory.md` and `People.md`, and imports.
   The migration sorts every older memory once with the same check. Both only add the mark.
3. **Only the user takes it off,** in Settings, Memories ("Not always") or with `/memory always <n> off`. A correction,
   a hand edit or saying it again keeps the choice. A new version of a marked memory stays marked, and the version it
   replaces is never sent again.
4. **It rides in the instructions part of every request,** before "About you", not in the message. So it is in every
   chat, helper, workflow step, scheduled run and resumed turn, since they all build their request in one place. It is
   there once however long the chat is, a forgotten fact is gone from the next request, and the bytes stay the same
   until a fact changes, so the provider's prompt cache keeps working. Its words say it is facts, not instructions.
5. **A small fixed budget.** The user's own safety facts first, then diet, then other people's, then the rest. Safety
   and diet may grow past the budget to a second, larger limit. What still does not fit is said, with how to look it
   up. Two facts cost about 200 tokens a request (most of it the fixed words); without any, nothing is added.
6. **People's facts always come too.** "Dinner for the team" names nobody. This changes ADR 0040, where a scheduled run
   carried no one: it now carries these facts, and nothing else about people.
7. **A quiet memory about what they cannot eat or take is still sent,** with "follow it, don't mention it". This
   changes ADR 0094 for these alone: any other quiet memory, a past diagnosis too, is still never sent unasked.
8. **Nothing of it goes out unasked.** The words tell the model so. In code, a search or a page's address with a health
   word that is in Enzo's records and that the user did not say in this chat asks first. A mail, invite or form with a
   health detail already says so on its card (ADR 0029).

## Limits

- The word check knows English, and words other languages share with it ("alergia", "vegetarisch"). For the rest the
  brain's choice when it saves counts, and an older memory is not sorted.
- `Memory.md` does not show the mark: an old copy saved over the file would then take an allergy off.
- Words are matched, not meaning: a fact is sometimes marked for nothing, which costs a few tokens.
- A helper's brief is written by the model. A health word in it counts as said in that helper's chat.
- What a real model does with the facts is not proven by the scripted tests: that needs a run on a real one.

## Verification

`server/tests/memory/test_always.py`: the asks from #448 through the gateway, both word lists, the same prefix from
message to message, corrections, off, quiet, no room, a paused chat, people, helpers and scheduled runs, a search and a
mail, and the migration.
