# ADR 0094 — Quiet memories: kept, but never brought up unasked

- **Status:** Accepted (2026-12-17). R3-01, round 3.
- **Spec:** §6.2 (memory), §11.2 (Memory.md the user edits), §14 (memory that gets in the way).
- **Builds on:** ADR 0089 (sensitive topics), R2-01 "What Enzo used" (#182).

## Context

Enzo recalls the few memories a new message is about and sends them with it. That is the point of memory, but some
facts the user wants kept without having them come up: a past diagnosis, an ex's name, a debt that is settled.
Today the only choices are to keep a memory, so it can come up any time, or to forget it. ChatGPT and Claude both
let the user shape what memory is used for; Enzo's memory page lists and forgets, nothing in between.

## Decisions

1. **A memory can be quiet.** Enzo keeps it, lists it and finds it when searching, but never brings it up by
   itself: it is left out of the memories recalled with each message (`Memory.recall`), so it never rides along
   and never shows in "What Enzo used" as recalled.
2. **Search still finds it, labelled.** `search_memory` returns quiet memories with `quiet: true`, and its
   description says: a quiet memory is one the user asked Enzo not to bring up; use it only to answer what the user
   asked about, and do not mention it otherwise. The user asking "what do you remember about me?" lists it.
3. **Stored as a column.** `memories.quiet boolean NOT NULL DEFAULT false` (migration 0038). A correction (a new row
   that `replaces` an old one) keeps the old row's quiet. Changing quiet changes the row in place: it is not a new
   version of the memory and does not mark it edited by hand.
4. **Memory.md shows it** as a word in the line's tag: `- Saw Dr. Lee about my knee. _(you said, 20 Nov 2026;
   quiet; #12)_`. Adding or removing `quiet` there by hand turns it on or off, like any other edit to the file.
5. **The user sets it** on the web Memories tab (a per-memory "Don't bring up" / "May bring up" button), with
   `/memory quiet <n>` and `/memory unquiet <n>` in the terminal, through `PUT /memory/{id}/quiet` with
   `{"quiet": true|false}`, or in Memory.md. The memory list (`GET /memory`) says which are quiet.
6. **The brain can save one quiet.** `remember` gains an optional `quiet` field (default false) for "remember this,
   but don't bring it up". The brain cannot make an existing memory quiet or loud: the user does, so a chat cannot
   silently hide or surface what the user chose.
7. **Out of scope:** People.md (people have their own recall), sensitive-topic refusal (ADR 0089, unchanged), and
   any rule finer than on or off (topics, times, chats).

## Consequences

- When some of the recalled matches are quiet, fewer memories ride with that message; Enzo does not reach further
  down the list to fill the gap.
- A quiet memory can still change Enzo's answer when the user asks about it, which is the point. It is not a
  privacy control: exports, backups and Memory.md still hold it (forget it to remove it).
