# ADR 0063 — Fork a chat

- **Status:** Accepted (2026-12-06). EZ-13 in `docs/research/delegation-backlog-2026-12.md` (provisionally numbered
  0069 there; renumbered on landing).
- **Spec:** §4 (the loop replays the stored history), §5 (compaction), §12.2 (approvals are the user's, per chat).
- **Builds on:** ADR 0005 (transcripts), ADR 0024 (compaction, stored texts), ADR 0029 (chat-scoped discretion
  rules), ADR 0049 (session approvals), #39 (every tool call answered).

## Context

People want to try another direction without losing the first one: ask again differently from an earlier point,
or keep a good chat and branch off it. Codex has `codex fork`, Claude Code `/rewind`. Enzo had no way back short of
a new chat and re-explaining everything.

## Decisions

1. **What the user does:** terminal `/fork` opens a picker of the chat's own messages (newest first; the first row is
   "the whole chat", which also takes what came after it unasked: a helper's report and Enzo's review of it);
   `/fork N` forks after the N-th exchange. Web: "Fork this chat" in the top bar, the same list.
   The app opens the fork; the original is unchanged and stays in `/chats`. Title: `<title> (fork)`, never doubled.
2. **Gateway:** `POST /conversations/{id}/fork {turns?}` → 201 `{id, title}`. `turns` counts user messages
   (schedule, brief and other origins count too, as they are turns); without it the whole chat is copied. 404 for an
   unknown chat, 422 for a bad `turns` or an empty chat, 409 while a turn runs ("stop it, or wait").
3. **Cut at a turn boundary only:** the copy holds every message before the (k+1)-th user message, so an exchange
   is never split. An approval still open at the cut is closed the way history repair closes it
   (`close_open_calls(..., NEVER_ANSWERED)` → "not run"), so providers accept the history (#39).
4. **Bytes, not objects:** messages are copied in one `INSERT … SELECT` inside one transaction, so stored bodies
   (Claude's thinking blocks, OpenAI's reasoning items) stay byte-identical: the fork's first request has exactly the
   original's prefix at that point and the provider's prompt cache still applies. The fork also keeps the
   original's provider: `conversations.affinity` (migration 0029) holds the original's id, which the router hashes
   instead of the fork's own (a fork of a fork keeps the first one), so automatic and tier routing pick the same
   provider with two or more connected.
5. **What comes along:** summaries made before the cut (`made_turn < kept`); the step records of the copied tool
   calls (times in the chat); the chat's discretion rules (a fork is never less careful than the chat it came from);
   the stored long texts the kept messages and summaries point to (`OutputStore.copy_chat`, 0700), so
   `read_stored_output` works in the fork; a text read after the cut stays the original's. They are copied inside
   the fork's transaction: if the copy fails (a full disk), nothing is saved and the half copy is removed. Pastes
   and retired results are stored again from the kept messages when the fork's prompt is built (ids are content
   hashes), so they need no copy.
6. **What does not:** session approvals (they live in memory per chat; the fork starts with none), pending approval
   decisions, the brain call ledger (cost stays with the chat that spent it), the pinned main-chat mark.
   Past-chat search chunks are not copied: the original is still indexed and found.

## Considered

- **Rewind in place (Claude Code's `/rewind`):** loses the first direction; Enzo's chats are records the user keeps.
- **Fork from any message, splitting a turn:** a reply without its tool results is not a valid history; the turn
  boundary keeps every provider's rules.
- **Re-serialising messages through the model types:** would drop unknown fields and re-order keys, breaking replay
  and the cache. The SQL copy never parses them.

## Consequences

- A fork costs no model call and replays from the cache.
- Not yet: "Fork from here" on a single web message (the panel lists them), forking a helper's or a workflow step's chat.
