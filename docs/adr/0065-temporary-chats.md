# ADR 0065 — Temporary chats

- **Status:** Accepted (2026-12-06). EZ-09 in `docs/research/delegation-backlog-2026-12.md` (provisionally numbered
  0068 there; renumbered on landing). Migration 0031. **How long one is kept is Atishay's call:** built with 7 days
  (the brief's suggestion), one constant (`TEMPORARY_DAYS`) to change.
- **Spec:** §6 (memory), §11.2 (transcripts are records: stored, then deleted, never skipped).
- **Builds on:** ADR 0018 (chats and trash), ADR 0030 (search by meaning), ADR 0040 (toolboxes), ADR 0050/0059 (coach).

## Context

Some questions should not shape Enzo: a gift for a partner, a health worry, trying something out. ChatGPT has
Temporary Chat and Claude has incognito chats: no memory made, not in the history.

## Decisions

1. **A flag on the chat** (`conversations.temporary`, `POST /conversations {temporary: true}`). Terminal `/temp`
   starts one; web "Temporary" (◌ at phone width). Both show `TEMPORARY_SIGN` (`@enzo/chat`) for as long as it is
   open, also when it is opened again. `/keep` (web "Keep this chat", `PUT /conversations/{id}/keep`) turns it into
   an ordinary chat. The apps never remember it as the chat to reopen (`enzo -c`, the web's last chat) until kept.
2. **Nothing lasting is made from it.** The turn's tools are the registry minus `TEMPORARY_NEVER`
   (`ToolRegistry.without`, which keeps toolboxes): memory, people, goals, ideas and playbook writers, helpers,
   workflows, scheduled tasks, reminders, watches, the daily brief and keeping files in the Library. A test fails if a
   name in the list stops existing. The brain is told in the context part that this chat is temporary, so it says it
   won't remember rather than pretending. The coach and other per-message notes are skipped, and its messages never
count towards a later chat's repeated asks (`Store.user_asks` leaves temporary chats out). A document dropped in it is
saved in the Enzo folder for Enzo to read but not kept in the Library (`POST /documents?temporary=true`; the apps pass
the chat's flag, so it works before a fresh terminal chat has an id), and never at the path of a kept file that is
missing now (`Library.paths`, casefolded): that hidden entry would come back holding it. Reading still works:
   Enzo knows the user's memories, About you and past chats in a temporary chat too (it is not a new persona).
3. **Never found again.** It is left out of `/chats` and the chat tools; nothing reaches the feed from it (it can
   schedule nothing); search by meaning never chunks
   it (`_chunk_turns` and stored texts skip it). Kept, it is indexed on the next pass like any chat.
4. **Deleted, not skipped:** the transcript is stored as usual (§11.2), and a runner worker deletes a temporary chat
   `TEMPORARY_DAYS` after its last activity: the later of its last message and `active_at`, which is set when the
   chat is made (so a fork of an old chat, holding old message times, is fresh) and when a turn is claimed (so a
   reply under way is never deleted under it). `active_at` is on the row, so a turn claimed while the delete runs
   keeps the chat (Postgres checks a row changed under a `DELETE` again); a turn for a chat deleted a moment ago is
   refused as not found. It cascades to messages, approvals, step records, chunks; its stored texts
   folder is removed). The spending ledger keeps its cost rows with no chat (no text in them).
5. **It cannot be the main chat** (`/pin` refuses: keep it first), and a fork of one is temporary too.
6. **What stays after the delete, on purpose:** the spending ledger (cost, no words); a privacy rule the user stated
   for every chat (it protects them; a rule for this chat only goes with it); and files in the Enzo folder (the user
   can see and delete those).
7. **Its images go with it, unless another chat holds them** (2026-12-18). The image store is shared by content, so
   the delete reads the expiring chats' messages first (`Store.expire_temporary`, one transaction) and lists the
   images they name (`named_in`: image parts and tool results' images). One is deleted (`ImageStore.forget`: its
   file, its record and every brain's copy) only when no chat that stays names it: not in a transcript, not in a
   summary, not as a picture Enzo made (`media_generations.image_id`). The id is matched as text there, which keeps
   too much, never too little. An image attached again in the last day (`keep` marks it fresh) is left alone: it
   may be in a message about to be sent.

## Not built

- An app-wide "always temporary" setting, and a different number of days per chat.
- An image attached in a temporary chat but never sent: no message names it, so it stays, as any unsent upload does.

## Tests

`server/tests/gateway/test_temporary.py`: nothing remembered and the coach not asked (the brain is offered no keeping
tool; an ordinary chat is), not listed, can't be main, a fork stays temporary, keep makes it ordinary; search never
finds it by words or meaning until kept; deleted 7 days after its last message with its stored texts while a newer
one, an ordinary one and the spending stay; the Library skips its files; a reply under way when the deadline passes
keeps the chat; a fresh fork of an old one gets its full days; its images go with it unless another chat's
messages, summary or a made picture name them, or one was attached again in the last day. `tests/skills/test_learn.py`: its asks never make a
routine until kept. `tests/library/test_library.py`: a document dropped in one is saved, not kept. `test_wiring` checks every `TEMPORARY_NEVER`
name exists. Terminal `Temporary.test.tsx` (also a dragged document), web `App.test.tsx` (also a dropped document),
SDK `client.test.ts`. Server and client mutations are all caught (counts in the PR).
