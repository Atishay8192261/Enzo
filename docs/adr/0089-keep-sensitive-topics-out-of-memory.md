# ADR 0089 — Keep sensitive topics out of memory

- **Status:** Accepted (2026-12-17). R2-04, option (b), decided by Atishay 2026-12-16.
- **Spec:** §6.2 (memory never keeps secrets), §11.2 (what Enzo writes down).
- **Builds on:** ADR 0082 (a setting kept in a file in the settings folder, with a gateway route and a command).

## Context

Claude keeps health and beliefs out of memory unless the user turns that on. Enzo refuses secrets
(`memory/guard.py`) and keeps everything else. Atishay chose (b): Enzo keeps remembering these topics as now, and a
switch, "Keep sensitive topics out of memory", turns the check on. It is off by default.

## Decisions

1. **The topics** are `health`, `beliefs` (religion or beliefs), `politics`, `sexuality` and `debts` (money owed),
   in `enzo.memory.sensitive.TOPICS` with the words the user reads.
2. **The field.** `remember` gains one optional field, `topic`: one of the five, or left out. Each fact of
   `note_person` gains the same field. Its description tells the brain to fill it only for those topics and to be
   honest. The classification is the brain's job: no second model run and no word lists.
3. **The check runs in code, before anything is written:** `Memory.remember(..., topic=)` and `People.note` ask
   `KeepOut.refusal(topic)` first. With the switch on and a topic, the memory is refused as a secret is: the error
   says "Not saved: it is about health, and the user asked Enzo to keep sensitive topics out of its memory." and the
   brain relays it. One sensitive fact in a `note_person` call refuses the whole call, so no person or fact of it is
   saved. With the switch off, or no topic, nothing changes.
4. **The topic is not stored.** With the switch off the field is ignored: no migration, and no database column or
   file that labels the user's life by topic. Turning the switch on later does not remove what was kept before; the
   user can forget it in `/memory` or Memory.md.
5. **Which writes are checked.** Only those where the brain chose what to store: the `remember` tool and
   `note_person`. There is no automatic extraction or consolidation after a chat in Enzo, and there is no `/remember`
   command: the brain saves a memory only by calling `remember` (a temporary chat has no `remember`, ADR 0065).
6. **Which writes are not checked, because the user typed or picked them:** editing Memory.md or People.md by hand,
   the memory import (the user ticks each line, ADR 0064), and `Memory.remember` called without a topic. The user chose
   it. `track_item` (what the user lends, borrows or owes) is left out: tracking money owed is what it is for, and the
   user asks for it.
7. **The setting** is `memory.json` in the settings folder (`{"keep_sensitive_out": bool}`), next to `brief.json`,
   read by `KeepOut` and written by the gateway only. A missing or broken file means off. It holds no secret and is
   in the backup (`CONFIG_PARTS`). `GET` and `PUT /memory/sensitive` (`{on}`, answering `{on, words}`) read and set
   it; the brain has no tool that can.
8. **Where the user sees it.** Web Settings, Memories tab: the checkbox "Keep sensitive topics out of memory".
   Terminal: `/memory sensitive` shows it, `/memory sensitive on|off` sets it.

## Not done

- A switch per topic. One switch covers all five.
- Checking a memory without a topic: if the brain leaves the field out for a sensitive memory, it is kept. The check
  trusts the brain's label, as asked.
- Removing sensitive memories already kept when the switch is turned on.

## Verification

- `server/tests/memory/test_sensitive.py`: on, a sensitive memory is refused with the reason and nothing is written
  (database and Memory.md); on, a memory without a topic is stored; off (the default), every topic is stored; the
  same for a fact of `note_person`; a hand edit of Memory.md, an import and a direct call without a topic are
  stored with the switch on; the file persists, and a broken one is off; the route reads and sets it, and the memory
  the gateway built honours it. `tests/test_backup.py` counts `memory.json`.
- Clients: SDK, terminal (`/memory sensitive`) and web (the checkbox) tests, like those of ADR 0082 and 0083.
- Mutation check by hand: each condition flipped, each killed by a test.
