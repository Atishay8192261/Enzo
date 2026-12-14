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
   exchange holding a word the search matched, by the same stemmed words (Postgres `ts_debug` with the `english`
   config, `SemanticIndex.first_word`: "pastries" shows the "pastry" line, "rain" never the "train" line), with who said
   it ("You: …", "Enzo: …"), cut to 160 characters around the word; when only the meaning matched, the exchange's first
   line. The "User:" / "Enzo:" labels a stored exchange carries are not searched as words (migration 0032), so "user"
   finds only chats where someone said it.
7. **Apps.** Terminal: `/chats <words>` (also `/resume <words>`) opens a picker "Chats that match: open one" with the
   title, how long ago and the line; Enter opens the chat. Nothing found: "No chat matches “…”. /chats lists them
   all." (plus "searched by words only" when meaning is off). `/chats` alone and Ctrl+R are unchanged. Web: a "Search
   chats" box at the top of the rail (wide screens, where the chat list is); typing waits 250 ms, results replace the
   list while there are words in the box, picking one opens it and clears the box, Esc clears it. The box takes at
   most 300 characters (the gateway's limit); a search the gateway could not run says "Search didn't work. Try
   again.", never "No chat matches".
8. **Each chat competes once.** Candidates are chosen one best piece per chat (`find(..., one_per_chat=True)`,
   `DISTINCT ON conversation_id`, by words and by meaning), so a chat that mentions a word in 30 exchanges cannot fill
   the 24-candidate pool and hide an older chat that mentions it once (review of PR #125). Words and meaning can still
   pick different pieces of one chat, so the two lists are fused per chat (`_ranked`): the chat is one place, ranked
   for both, shown at the piece with the words (the line a person can check), and a page holds as many chats as asked
   for (review of PR #145: two places per chat once left one of 13 out).

## Not done

- ~~No search on the narrow web layout~~: the phone drawer has the same rail and search box (ADR 0072).
- The main chat and Ideas keep their own ordering; search results are ordered by match only.
- Words are searched in the indexed pieces of each exchange (ADR 0030: at most 12 pieces of 800 characters). A word
  that appears only past about 9,600 characters of one exchange is found by meaning, if at all, not by words.
