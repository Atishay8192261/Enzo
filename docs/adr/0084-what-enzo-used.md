# ADR 0084 — What Enzo used: the memories and past chats behind a reply

- **Status** — Accepted. Round 2, R2-01 (ChatGPT and Claude both show which memories shaped a reply). Migration 0035.
- **Spec** — §3 step 2 (recall before each message), §6.2 (memory), §6.3 (past chats), §11 (privacy).
- **Builds on** — ADR 0007 (memory rides with the new message), 0030 (search by meaning), 0065 (temporary chats), 0080
  (sources shown right under a reply).

## Context

Before each message Enzo recalls memories and excerpts of past chats and puts them in the prompt. The user saw only a
token count ("Memory and notes" in the usage line). They could not tell which memory shaped an answer, so they could not
correct a wrong one or trust a right one.

## Decisions

1. **Record what really went into the prompt.** After `fit_recall` trims to the recall budget (weakest past chats first,
   then weakest memories), the ids that remain are saved: memory numbers and past-chat ids, tied to the user's message
   (`reply_recalls`: `conversation_id`, `message_seq`, and `memory_id` or `chat_id`). What was found but cut for room is
   never recorded or shown. Rows are written in the same transaction as the turn's first save, so a turn that is not saved
   leaves nothing. A turn that recalled nothing writes nothing.
2. **Ids, read back as words when shown.** Text is not copied. A memory is read from Enzo's memory when the reply is
   shown, so one forgotten or replaced since reads as "a memory you have since forgotten or changed", never its old words. A past
   chat shows its title ("an untitled chat" when it has none). `memory_id` has no foreign key (forgetting deletes the
   memory); `chat_id` cascades, so a deleted chat takes its line with it, and a chat in the trash is left out like it is
   elsewhere (`Store.titles`).
3. **Delivered the way a reply's files and sources are.** The turn's `done` event carries `used`
   (`{memories: [text|null], chats: [title|null]}`, or null), and `GET /conversations/{id}/messages` puts `used` on the
   reply that carries the turn (`reply_of_message`, the same reply that carries files and cards). A turn waiting for a yes
   shows it with the reply that ends it. No new endpoint.
4. **The wording lives once, in `@enzo/chat`** (`used.ts`): "Used 3 memories, 1 past chat", with the singular right ("1
   memory", "1 past chat") and nothing when both are zero. No tool names anywhere.
5. **Web:** a small dim line under the reply, a disclosure that opens to one line per memory and per chat. **Terminal:**
   the same line always; with details on (`/details`, on by default) each item is listed under it. No new command.
6. **Temporary chats do recall** the user's memories and past chats (ADR 0065, "reading still works"), so they show what
   they used, and the rows go with the chat when it is deleted.

7. **Acting on a memory from the list** (2026-12-18). `used` also carries `memory_numbers`, each memory's number beside
   its words (null beside a forgotten one; an older server leaves it out). The terminal lists a standing memory as
   "#7 Likes oolong" and, when any number shows, ends the list with "Forget one with /forget <number>, or tell Enzo
   what changed." (`usedLines(used, true)`, `USED_HINT` in `@enzo/chat`). The web list is unchanged.

## Not built

- Opening a memory from the web list to edit or forget it (use the Memory panel or tell Enzo).
- Which part of a past chat was used, or why a memory ranked as it did.
- Showing what recall found but the budget cut.
