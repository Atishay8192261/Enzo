# ADR 0070 — Search your chats

- **Status:** Accepted (2026-12-07). EZ-10 in `docs/research/delegation-backlog-2026-12.md`.
- **Spec:** §6.3 (search by meaning), §10 (apps).
- **Builds on:** ADR 0018 (chats and trash), ADR 0030 (search by meaning), ADR 0065 (temporary chats), ADR 0067 (the
  web Workbench and its chat rail).

## Context

`/chats` lists recent chats only, and the web rail the last 20. The brain could already search past chats
(`search_past_chats`), the user could not. ChatGPT and Claude both search chat history.

## Decisions

1. **One endpoint, `GET /conversations/search?q=&limit=`** (the brief said `/chats/search`; every chat route lives under
   `/conversations`). 1–300 characters, at most 20 results (10 by default). Registered before
   `/conversations/{id}`, so "search" is never read as a chat id.
2. **The same hybrid search as the brain** (`SemanticIndex.chats`: vectors + words, RRF, ADR 0030), over **what was
   said in chats only** (`turn` chunks): never pages, files or documents a chat read, never memories. Each chat comes
   once, at its best exchange; best first.
3. **A stricter floor for meaning than the brain's** (`floor=tuning.chat_floor`, 0.35 for MiniLM, instead of
   `search_floor` 0.20): the brain weighs what it finds, a person reads a list. Measured with the real model: nonsense
   words ("zzznothing", "asdf qwer", "taxes") score ≤ 0.21 against every chat, real paraphrases 0.43–0.69 ("trip to
   Portugal" finds "Plan a weekend in Lisbon"). Found by words, a chat always counts.
4. **Found at once.** Turns not yet chunked are chunked before the search (no wait for the background pass), so a word
   said a moment ago is found by words at once, and by meaning once embedded. With the model off or not ready yet,
   the search is by words only and says so (`by_meaning: false`).
5. **Never temporary chats or the trash:** temporary chats are never chunked (ADR 0065); the trash is filtered as for
   every search.
6. **Each result: id, title, when the matching exchange happened, and the line that matched**: the first line of the
   exchange holding a word of the question (any case, words of 3+ letters), with who said it ("You: …", "Enzo: …"),
   cut to 160 characters around the word; when only the meaning matched, the exchange's first line.
7. **Apps.** Terminal: `/chats <words>` (also `/resume <words>`) opens a picker "Chats that match: open one" with the
   title, how long ago and the line; Enter opens the chat. Nothing found: "No chat matches “…”. /chats lists them
   all." (plus "searched by words only" when meaning is off). `/chats` alone and Ctrl+R are unchanged. Web: a "Search
   chats" box at the top of the rail (wide screens, where the chat list is); typing waits 250 ms, results replace the
   list while there are words in the box, picking one opens it and clears the box, Esc clears it.

## Not done

- No search on the narrow web layout: it has no chat list to search over yet.
- The main chat and Ideas keep their own ordering; search results are ordered by match only.
