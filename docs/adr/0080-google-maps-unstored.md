# ADR 0080 — Google Maps, with results that are never kept

- **Status** — Accepted (Atishay, 2026-12-15: "Build Maps unstored").
- **Spec** — §7.2 (tools), §8 (connectors), §11.2 (what is stored), §14.

Places, routes, travel times and the weather come up in everyday asks ("a quiet café near the
office", "how long to the airport at 5"). Web search answers them badly. Google's **Maps
Experience agent tools** (an MCP server, formerly Grounding Lite; docs read 2026-12-15) answer
them well, with the user's own Maps Platform key. That fits bring your own account.

Their terms set two conditions:

- "You are responsible for ensuring that Google Maps Content is not cached by, stored by, or
  used to improve the LLM that you choose to use" (overview page, read 2026-12-15). The Maps
  Platform terms also forbid caching or storing Maps content in general.
- Each result carries an `attribution` (a title and a link). Those sources must appear right
  after the generated content and be viewable within one interaction. "Google Maps" must be
  shown as written: never translated or wrapped.

Enzo stores every tool result in the transcript and the tool ledger (§11), so the first condition
needs new machinery.

## Decisions

1. **A connector, like GitHub.** `enzo.connectors.maps` lists Google's server
   (`https://mapstools.googleapis.com/mcp`, key in `X-Goog-Api-Key`).
   - The key is connected with `/login maps` and kept in the vault (ADR 0009).
   - It is checked with a free `v1:resolveNames` call:
     - 400 `API_KEY_INVALID` says copy the key again;
     - 403 says turn the service on, allow it on the key and switch billing on (with a link).
     - Both are `KeyAdviceError`: an `AuthError` whose words Enzo wrote, so Connect and Check
       show them as they are (any other refused key still reads "<provider> rejected this key").
   - Tools refresh at start and when the account changes. The newest refresh decides: a listing
     still waiting on Google when the user disconnects installs nothing (`Connectors._latest`).
   - The tools live in a "maps" toolbox (ADR 0040), so `RESERVED` covers the name. A server of
     the user's saved as "maps" before this (ADR 0062) is not started, and neither that nor
     removing it touches Enzo's own Maps tools (`UserConnectors._drop_tools`).
2. **Five reads, Essentials only.** Offered: `search_places`, `lookup_weather`, `compute_routes`,
   `resolve_names` and `resolve_maps_urls`. All are reads with `readOnlyHint`, so none asks
   first. What the user asks about still goes through the privacy check as a search (`check_reads`).
   Google bills some options as Pro, and those are removed from the schemas the brain sees, so
   every call stays Essentials (10,000 free a month) or free:
   - `includeExtendedDetails`;
   - `pageSize` (more than five places);
   - `routingPreference` (traffic-aware routes);
   - more than ten stops (`maxItems`);
   - pollen (the weather enum keeps `WEATHER` and `AIR_QUALITY`).

   `search_along_route` is Pro on every call and is not offered. Schemas are strict, so a Pro
   option the brain sends anyway is refused before it reaches Google.
3. **Results are never kept** (`Tool.unstored = "Google Maps"`, `enzo.tools.unstored`):
   - `ConversationService._save` writes a **stub** in place of each such result, in the
     transcript and in the tool ledger alike. Which tools these are comes from the registry,
     which remembers every such tool it ever held (`ToolRegistry.unstored`): a result is left out
     even when Maps was disconnected while its call ran. The stub is a line saying the result was not kept,
     plus the sources as JSON.
   - The whole result answers its own turn from memory.
   - The tools are `keep_whole`, so a long result is never written to a stored text (ADR 0024).
   - Error results are kept as they are: they hold Google's message, not Maps content.
4. **Within one turn only.**
   - While a turn waits for an approval, the whole results are held in memory per chat
     (`ConversationService._live`). `resume` puts them back by call id, so the brain carries on
     with exactly what it saw.
   - They are dropped when the turn ends (unless it stopped for approval) and when a new message
     starts a turn.
   - Every later turn sees the stub, so the brain calls the tool again for current details.
   - A gateway restart during an approval loses the held copy. That turn then resumes with the
     stub, which is acceptable.
5. **Replay data.** Claude's thinking binds the messages before it (ADR 0024 #15). Once a
   result becomes a stub, the thinking recorded after it in that turn no longer matches, so the
   prompt view drops replay data after a stub within its own turn (`_after_stubs`). Later turns
   were made with the stub already and keep theirs.
6. **Sources follow the reply.**
   - Each source is the result's `attribution`, found anywhere in its JSON. A source is kept
     only if:
     - its link is https with no spaces or control characters;
     - at most 20 per result;
     - its title is made printable and cut to 200 characters.
   - The `done` event carries `sources` (`service`, `title`, `url`; empty while waiting for
     approval).
   - A stored chat's messages carry them on the reply they go with, read back from the stubs.
   - The web app shows them right under the reply's words: `Google Maps` in a
     `translate="no"`, no-wrap span, then each title as a link.
   - The terminal shows `Sources: Google Maps`, then each title and its link on lines of
     their own.
   - `enzo ask` prints one `Google Maps: title url` line per source on stderr, and `--json`
     carries `sources`.
   - The SDK refuses a `done` whose sources are malformed or not https.
7. **Walking routes.** Google marks `WALK` routes as beta and asks apps to show that warning
   with them. Its own enum description saying so stays in the schema the brain reads; nothing
   in code adds it.
8. **Price check.** A reopened turn that read unkept results is not price-checked (ADR 0079):
   its words are gone, so every price would look unchecked. It was checked when the reply came.
9. **No prompt cache while a request holds a whole result** (Atishay, 2026-12-16: "turn prompt
   caching off for turns that use Maps").
   - The registry marks each whole result of an unstored tool (`ToolResult.unstored`; never an
     error, which holds Google's words). The mark lives only in memory: a result without it
     serializes as before, and a stub never has it. A resumed turn gets its marked results back
     with the rest of the whole result (#4).
   - `enzo.brain.models.cacheable(messages)` is false while any message holds a marked result.
   - Claude: such a request goes without `cache_control`, so nothing is written to or read from
     its cache.
   - OpenAI caches on its own. On GPT-5.6 and later, `prompt_cache_options.mode: "explicit"` with
     no breakpoint "does not use prompt caching or create cache writes" (prompt caching guide, read
     2026-12-16). Earlier models reject the option, so a brain sends it only when `brains.toml`
     says it can (`cache_off = true`, set on the three GPT-6.x brains). A user's own brains file
     naming an older model leaves the request as before: OpenAI's cache stays on for it, as for
     xAI. A copy of the catalog made before this change (`ENZO_BRAINS_CONFIG`, a test setting used
     by `scripts/compaction-check.py`) lacks the flag too, so it keeps the cache on until
     copied again. Guessing the switch from model names was weighed and rejected: a wrong guess
     makes every Maps reply fail (HTTP 400). The ChatGPT plan route
     refuses the option for all three (live, 2026-12-30: HTTP 400 "prompt_cache_options is not
     supported on this model"), which failed every Maps reply there. So the plan gets requests
     without it, and OpenAI's own cache can hold Maps content for a turn, as with xAI and Kimi.
   - xAI (Grok) caches automatically and documents no way to turn it off (docs.grok.com, read
     2026-12-16). Moonshot (Kimi) prices cache hits and documents no switch in pages a script can
     read. Both requests go unchanged: Maps content can sit in those providers' caches for a
     turn. Atishay knows.
   - Only these requests change. The turn's requests before its first Maps result, and every
     later turn (which holds stubs), are cached as before, so the cost pins stay.
10. **A saved reply may repeat Maps details** (Atishay, 2026-12-16): a reply such as "Blue Bottle
    opens at 7", with its sources under it, is kept like every reply. Other agents do the same, and
    he accepts the small risk. No code change.

## What else was checked, and the gaps left

- Summaries (ADR 0024) cover only turns before the current one, which hold stubs, so no summary
  is written from a whole result. The brain-call ledger keeps counts and costs, never prompts.
  Logs never hold message text (ADR 0019).
- The reply itself is kept, as every reply is: it may restate a few details (a name, an opening
  time) in Enzo's own words. Google's attribution page calls a reply built from Maps the "Maps
  Experience agent tools result" and puts its record under "the applicable data caching and
  storage limits". Atishay accepted this (#10).
- The model provider side: Enzo sends OpenAI `store: false`, and no prompt cache is used for a
  request holding a whole result on Claude or OpenAI (#9). Those requests cost more (no cache
  reads within the turn). xAI and Moonshot offer no switch (#9).
- The privacy check reads the text in a Maps call's arguments, and since 2026-12-16 (#172,
  ADR 0029 "Points") its coordinates too: a `LatLng` object is read as "lat, lng" text, and a
  point within about 110 m of one the user typed (in this chat or memory) asks first, like their
  address. A point from an earlier Maps result, already Google's, goes without a card.
- Nothing stops the brain from calling `remember` with a Maps detail the user asked it to keep.
  That is the user's own memory, made on their request; nothing does it on its own.

## Alternatives considered

- **Store the results and delete them after the turn.** Rejected: the data would still reach
  the database, backups (ADR 0068) and forks (ADR 0063).
- **Keep results for the whole chat in memory.** Rejected: the terms forbid caching, and a
  restart would make chats behave differently.
- **Offer the Pro options with a cost card.** Not now: Pro is 5,000 free a month and then
  billed, and the everyday asks do not need them.

## Verification

- Live (2026-12-15) against Google's real server with a fake key:
  - five tools listed, with the Pro fields gone;
  - the weather enum is `WEATHER` and `AIR_QUALITY`, and stops are capped at 10;
  - a call answered "API key not valid", which stops Maps until `/login maps` (`auth`);
  - the key check raised the right error.
- Tests:
  - `tests/agent/test_unstored.py`:
    - the transcript and ledger never hold the result;
    - the brain sees it in its turn and only the stub later;
    - resume after an approval restores it;
    - a new message forgets it;
    - nothing stays held after a turn;
    - a result is left out when Maps was disconnected while its call ran (a background turn).
  - `tests/tools/test_unstored.py`: source parsing and filtering, `_after_stubs`, the price-check skip.
  - `tests/connectors/test_maps.py`: Google's own schemas narrowed, Pro refused before
    Google, the key check, its advice on Connect and Check, an auth stop, tools following the
    account, a slow listing after a disconnect; the bodies the Claude SDK sends over a Maps turn
    and the next one (no `cache_control` only while the whole result is in the request).
  - `tests/brain/test_anthropic_brain.py`, `tests/brain/test_openai_brain.py`: no cache on a
    request holding a marked result (OpenAI, API key and plan; never for xAI or Moonshot).
  - `tests/agent/test_unstored.py`: only whole results are marked (never errors or other
    tools), the mark never reaches a dump, and a resumed turn keeps it.
  - `tests/connectors/test_custom.py`: a user's server saved as "maps" leaves Enzo's tools.
  - `tests/gateway/test_wiring.py`: tools at start in the "maps" toolbox.
  - `tests/test_ask.py`: the `enzo ask` output.
  - Client tests in the SDK, chat, web and terminal apps.
- A real key and a real reply are pending the laptop.
