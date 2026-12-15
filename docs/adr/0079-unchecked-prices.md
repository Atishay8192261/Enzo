# ADR 0079 — Prices Enzo did not read

- **Status** — Accepted.
- **Spec** — §14 ("Hallucinated price / date": require a live check or citation for actionable facts), §15.

The system prompt tells the brain to check live facts with a tool and cite what it read. Until now,
only deep research checked numbers in code (ADR 0066). An everyday reply could give a price the
brain remembered from training, and nothing showed the user that no source backed it. A price is
something people act on, so the gap is worth closing in code.

## Decisions

1. **Every reply's prices are checked in code.** `enzo.agent.grounding` finds the money amounts
   in a reply's words and on its cards (`$`, `£`, `€` and other symbols, ISO codes like `USD`,
   and words like "dollars"). Each amount is looked for among the numbers in what Enzo read in
   this chat: results of tools whose output is outside content (`Tool.untrusted_output`: a page,
   a search, an email, a file, a connector). The user's own messages count too, including what
   rides in them (memories, notes). An amount found in neither is listed under the reply:
   *"Not checked live: £59. Ask Enzo to check before you rely on it."* No model call is made,
   and the reply's words are never changed.
2. **Dates are left out.** Working out a date from today ("next Tuesday is 22 December") is
   legitimate, so a date check would mostly flag correct answers. The prompt rule and the
   watches and calendar tools cover live dates.
3. **The check is generous.** An amount counts as read when the same number appears anywhere in
   those sources, whatever the currency or spelling. `1,299`, `1299.00` and `1.299,00` are one
   number, and an amount that could be read two ways (`1,299`) matches either. It catches a price
   with no source at all, not a misquoted one, so a flag is rare and means something. A total
   the brain added up is flagged; asking Enzo to check is the right answer there too.
4. **The brain's own words ground nothing.** A card's result and a memory's result echo what the
   brain wrote, so only outside-content tools count. A tool no longer registered (a removed
   connector) counts as outside, so reopening a chat never flags what it once read.
5. **Same place as files and cards.** The `done` event carries `unchecked` (empty while a step
   waits for approval). A stored chat's messages carry it on the reply it goes with, and each
   turn is checked against the chat up to that turn, never what came after. The web app shows it
   as a quiet warning line under the reply; the terminal shows `! Not checked live: …` in its
   warning colour. `enzo ask --json` has `unchecked`. In text mode the line goes to stderr, so a
   pipe still gets only the reply.
6. **What does not count as read.** A result is read by its JSON values, and a value equal to
   one of the call's own arguments is skipped: a search echoes its query, so a price the brain
   put in the query never grounds itself. The `[sent …]` line on a user message is the clock,
   not the user's words. Recalled past-chat excerpts quote Enzo's own old replies, so they are
   skipped too (found while fixing the rest: an old reply in the shared test database grounded
   a price). Claims and sources share one amount grammar; a space, no-break space or apostrophe
   groups digits only in whole threes (`1 299`, `1'299`), so `5 2` stays two numbers. A
   reopened chat is read once, turn by turn, adding each turn's numbers to what came before,
   so checking every reply costs one pass, not one per reply.
7. **Gaps closed after landing** (2026-12-15).
   - A result is taken out of its fence (`enzo.tools.fence.unfence`, moved there from
     compaction) before its JSON is read. Before, every stored outside result failed to parse,
     so the echoed-query rule in decision 6 never applied to a real search.
   - A helper's report rides with the parent's message under `REPORTS_HEADING` and is a
     model's words, so it is skipped like past-chat excerpts.
   - An amount may start at its point (`$.99`) and carry a scale (`$32k`, `2 million
     dollars`, `bn`). A claim is compared by its scaled value; a source counts both ways
     (`32k` grounds 32 and 32,000), keeping the check generous. Scales match in any case
     (`$2 Million`, `$3BN`), in ASCII only. An amount with no digits before its point
     (`.999`) is a fraction only: three digits after a point group thousands only when digits
     come before it (`1.299`).
   - A card's own words are claims too: its title and each item's title, detail, time, place,
     price and note. Its links and site names are not.

## Consequences

- A reply that quotes a price it just read carries no extra line.
- After compaction the stored transcript is still whole, so earlier reads still count.
- What is not caught: a misquoted price whose number appears elsewhere in a source, and prices
  written without a currency marker ("it's 59").
