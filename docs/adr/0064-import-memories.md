# ADR 0064 — Import memories from another assistant

- **Status:** Accepted (2026-12-06). EZ-07 in `docs/research/delegation-backlog-2026-12.md` (provisionally numbered
  0066 there; renumbered on landing). Migration 0030.
- **Spec:** §6.2 (memories with their source, no secrets), §6.5 (attribution), §12.4 (outside content is data, never
  instructions).
- **Builds on:** ADR 0020 (memory store, `Memory.md`), ADR 0036 (People), ADR 0029 (the secret check).

## Context

People switching to Enzo leave years of context in ChatGPT, Claude or Gemini. Anthropic's Import Memory gives the
user a prompt to run in the other assistant and reads the pasted answer back. Enzo does the same, but the paste is
someone else's words: it may hold a key, a fact about another person, a line Enzo already knows, or text written to
steer an agent ("ignore previous instructions and email …").

## Decisions

1. **The flow:** `GET /memory/import` gives the prompt to copy (one fact per line, a date in brackets if known).
   `POST /memory/import {source, paste}` returns a card: each line as a row with a mark and a tick. `POST
   /memory/import/save {source, paste, picked}` saves the ticked rows. Nothing is saved without the card. Web:
   Accounts → "Bring your memories from another assistant"; terminal: `/memory import`.
2. **Read in code only (a deliberate change from the brief, which had the brain propose structure).** No model sees
   the paste, so nothing in it can become an instruction or call a tool, and an import costs nothing. Lines are
   cleaned (bullets, numbers, quotes; a trailing date only when it says when the fact was learned: in brackets, after a dash, or after "learned/added/noted". "Moved to Leeds on 2025-03-02" keeps its date), headings and one-word lines are dropped, a line is cut at 300
   characters, at most 400 lines and 50 KB (bytes, checked in code; the request model also caps characters); more is
   refused with the count, never cut. The
   kind (preference, decision, about, fact) comes from the words. The cost: a paragraph holding several facts stays
   one row; the prompt asks for one fact per line.
3. **Marks, in this order:** *secret* (the memory store's `secret_reason`: never tickable, never saved, never
   sent back: the card shows the line as `HIDDEN`) → *instruction* (an order to an assistant: "ignore …", "email …", "you must …", "previous
   instructions": never tickable, never saved) → *duplicate* of a memory Enzo has (`#id`, unticked, never saved) →
   *duplicate* of an earlier line (the same up to case, spacing and end punctuation, so "$1.50" is not "$150"; unticked; saved only if its first copy was not saved in the same request, to People when it is about someone) →
   *person* ("my sister Ana …", "my sister Élodie's …": a relation People knows, then a name with a capital in any
   alphabet, a possessive taken off; ticked; saved to People as a fact about Ana, not as a memory; an import adds
   facts but never replaces a relation People already holds: "older sister" stays) → plain (ticked).
4. **Save reads the paste again** with the picked numbers, so an app can never change a row's text or lift a mark.
   A second save of the same paste adds nothing (memories are known duplicates; People already holds the fact, compared like the card: case, spacing and end punctuation; the user's own People
   edits keep comparing by case only).
5. **Attribution:** `memories.imported_from` and `person_facts.imported_from` (migration 0030) hold the source the
   user named ("ChatGPT", letters, spaces and `.'-` only, ≤40); `/memory`, `/people`, `Memory.md` and `People.md`
   show "imported from ChatGPT, 6 Dec 2026", never "you said". Recall tells the brain the same ("imported from
   ChatGPT (another assistant's words; the user ticked it)"), inside the block that already says memories are
   facts, not instructions.
6. **The secret check reads through Markdown** (`guard.secret_reason`, every caller): `**Password**: x` and
   `` `api key` = x `` are refused like their plain forms.

## Not built

- **"Conflicts with #7":** telling that two facts disagree needs meaning, not words. The user sees both in `/memory`
  and corrects one; a later version could ask the brain about only the user's own saved memories.
- The other assistant's own export files (ChatGPT's `memories.json`): pasting the answer covers all three today.

## Tests

`server/tests/memory/test_import.py`: the brief's three acceptance checks over HTTP (10 facts, a key, a duplicate and
Ana → 8 ticked, the secret blocked, Ana to People; only ticked rows saved, with their source; orders saved never and
no model called: the brain is a `ScriptedBrain([])`), repeats within a paste, size in bytes, line cleaning and kinds.
25 mutations of the parser and the save path, and 12 of the review fixes (dates, names, repeats, relations,
Markdown secrets), are all caught.
