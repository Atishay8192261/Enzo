# ADR 0018 — Chats start fresh, are created by their first message, and can be reopened

- **Status:** Accepted (2026-11-20).
- **Issues:** #57 (the opening screen flashed, then every window jumped into the same last chat)
  and #38 (no way to list or reopen past chats). Atishay: pair them, ship them in v0.1.1.
- **Spec:** §10.2 (main chat and side chats; old work must stay reachable), §11.2 (the transcript
  is kept).

## Decision

1. **Start:** `enzo` opens a new chat; `enzo -c` / `--continue` reopens the last one. This
   follows Claude Code (`claude` / `--continue` / `/resume`) and Codex (`resume`).
2. **Created by the first message:**
   - A fresh chat has no id until its first message is sent. The gateway then creates it, with
     any model or tier picked before.
   - So `enzo` draws the opening screen once and keeps it, never jumping into old work.
   - Two windows are two chats.
   - Quitting an untouched chat leaves nothing behind: no empty chats in the list.
   - The web app keeps reopening its last chat until its own pass (#37); `useChat` takes
     `start: "last" | "fresh"`.
3. **`--continue` draws no opening screen.** It waits for its chat instead, so nothing flashes.
4. **The list:**
   - `GET /conversations` lists chats that have at least one message, most recently active first
     (by their last saved message). It gives each one's title, when it was last active and how
     many messages the user sent.
   - The terminal opens it with Ctrl+R or `/chats` (alias `/resume`): type to filter, Enter
     reopens.
   - The opening screen offers the newest chat.
5. **Titles:**
   - A chat is named after the first line of its first message, made printable and cut to 60
     characters. A model-written title can come later (it would cost a call per chat).
   - `PATCH /conversations/{id}` renames it (`/rename`). A rename is never overwritten.
   - Migration 0004 names chats saved before this.
6. **Trash, not deletion:**
   - `DELETE /conversations/{id}` sets `archived_at`: the chat leaves the list, but stays in the
     database and can still be opened by its id (a window that has it open keeps working).
   - `/delete` asks first, with "No, keep it" as the first choice.
7. **The trash (added Dec 2026):**
   - `GET /conversations/trash` lists chats in the trash, most recently deleted first, with
     `trashed_at`. Empty chats and temporary chats are left out (temporary chats go on their own,
     ADR 0065).
   - `POST /conversations/{id}/restore` clears `archived_at`, so the chat is back in the list as
     it was: 404 for an unknown chat, 409 if it is not in the trash. What was approved for its
     session stays ended: approvals are not brought back.
   - The terminal: `/trash` shows a numbered list, `/trash restore <number>` brings one back.
     `/delete` now says where to find it.
8. **Delete forever (added Dec 2026):**
   - `DELETE /conversations/trash/{id}` deletes one chat in the trash for good (404 if it is not
     in the trash); `DELETE /conversations/trash` deletes every chat in it. Both answer
     `{"chats": n}`. A chat that is not in the trash is never touched, nor one that got there after the press, while
     a helper's last step was still running.
   - What goes: the chat's messages, steps, approvals, summaries and search rows (the foreign
     keys cascade), its long texts on disk (`context/<chat id>/`), the pictures no other chat
     shows (a picture that a scheduled task, a memory or anything else that stays names is kept),
     and the prompt of any picture Enzo made for it (the picture goes too, unless another chat
     shows it). Temporary chats now take that prompt and picture with them too.
   - The work only that chat started goes too (Atishay, 2026-12-23: "wipe that too"): its
     helpers, the helpers they asked in turn, and their own working chats (with what those
     held, the same way), and the workflow runs started from it, with their steps. A helper or
     run still at work stops first: nothing new starts in its chat, and a step it already began
     (an allowed action) finishes. The delete waits up to 20 seconds for that; past that it
     answers 409, deletes nothing, and a later delete finishes the job.
   - What stays: what Enzo made from the chat. That is memories, people, goals, scheduled
     tasks, watches, ideas, tracked items, Home panels, Library text, privacy rules said in it
     that hold for every chat, the spending ledger (with a model call's error text) and every
     file in the Enzo folder. They lose their link to the chat. So do a workflow run a
     scheduled task started and a helper another chat still asks for. A Library file a helper
     made stays too, but not the helper: keeping it kept every word of its chat.
   - Outside Enzo's reach: a backup made earlier still holds the chat, and Postgres keeps
     deleted rows on disk until it reuses the space (a `VACUUM FULL` rewrites the tables).
   - The database work is one transaction, and it also lists what is left on disk (table
     `pending_removals`: each deleted chat's long-text folder, and each image only deleted chats
     held). The files go after the commit, and an entry goes once its file is gone. A file that
     won't go keeps its entry and is logged by count, never by name or text. Temporary chats
     use the same list when they expire.
   - Only what is listed is retried: on every tick of the temporary-chat runner (every 30
     seconds) and after every delete. Before each try it checks again: a folder only while its
     chat is not in this database, a picture only while no text column in `PICTURE_TEXT` (a
     chat, a summary, a scheduled task and its runs, a memory, a helper's request, brief or
     report, a Home panel, a workflow, a note, an idea, a Library text, ...) names it. A test
     fails when a text column is in neither `PICTURE_TEXT` nor `NO_PICTURE`. Nothing that isn't
     listed is ever removed, so Enzo started on a copied, another or an empty database never
     costs a live chat its files.
   - An entry waits when it is not due (`not_before`): a picture kept again in the last day
     waits until a day after it was kept, before any search for it, and a failed try waits a
     minute, then twice as long after each failure, up to a day. So a waiting picture is not
     searched for in all chat text on every tick.
   - Leftovers from before this version (a temporary chat's folder that would not go) are not
     listed, so they stay on disk.
   - Database errors are logged with `hide_parameters`, so SQLAlchemy leaves a statement's
     values (a message's words) out of the traceback. Postgres's own error message can still
     quote a value (a constraint's detail line, for one), so a rare error may carry a few
     words of a chat into the log.
   - Nothing is deleted forever on its own. The terminal asks first (`/trash delete <number>`,
     `/trash empty`), with "No" first; closing the question without an answer is a no. The web
     app has Settings > Deleted chats: Restore, Delete forever and Empty trash, each asking first.

## Consequences

- The web app shows the trash in Settings > Deleted chats.
- "Also open in another window" is not shown. With fresh starts, two windows share a chat only
  when the user opens the same one on purpose.
- Search covers titles only, not the messages inside chats (later, with memory, spec §6).
