# ADR 0128 — Enzo searches, reads and researches the web itself

- **Status:** Accepted as a direction (2026-12-24, Atishay: drop Tavily, build it in the project). The default once
  decision 6 is met.
- **Spec:** §7.2.2 and §7.2.4 (browser, text-fetch), §12.4 (untrusted content), §12.5 (what leaves the computer)
- **Replaces, when done:** decision 1 of ADR 0011 and ADR 0114 (Tavily). **Builds on:** ADR 0027 (browser), 0066 (research).

## Context

All of Enzo's web search is one rented service, Tavily. Atishay wants the search, research and browser agent to be
Enzo's own. No program can hold an index of the whole web, so something outside must still say which pages exist. What
Enzo can own is the rest: wording the searches, asking several places at once, ranking, reading, checking, citing.

## Decisions

1. **Public sources asked directly** (`enzo.search`): Wikipedia in the language asked, a subject's official site from
   Wikidata, its "Current events" page and Deutsche Welle's feeds (news, so no single source decides), GDELT (world
   news), Hacker News, Stack Overflow, GitHub, arXiv, Open-Meteo (weather). No key, no account. The topic decides
   which ones hear the query, so a question on cooking never reaches a code site. Each is asked no faster than its own
   published rule, and one that says "too many requests" is left alone for as long as it asks.
2. **No search engine's result pages.** Read on 2026-12-24: Bing, Brave and Mojeek disallow `/search` in robots.txt,
   and Mojeek's terms ban automated use and scraping. DuckDuckGo's plain page lets robots in, but its acceptable-use
   policy forbids showing any part of it inside another service. A self-hosted meta search (SearXNG) reads those same
   pages. Enzo does not go round a site's rules, so all of them are out.
3. **The wide web comes through the AI account the person already connected**, as one more source: OpenAI documents web
   search as available to a ChatGPT sign-in, and Anthropic sells it on the person's own key. No new company
   and no new account. A person with only a local AI has the public sources alone, and none of those knows products or
   places. So such a search (`shopping`, `places`) fails instead of showing forum posts, and the job can go up to a
   connected account (ADR 0140). Mwmbl, a free index, was tried: its terms ask each user for an account and a key.
   Live prices have no source either, by their terms (read 2026-12-30): CoinGecko forbids storing its data or deriving
   from it, Coinbase forbids apps for anyone but oneself, and no keyless source of share prices was found.
   A model lists what that search found, so a page keeps the address the provider's own record gives, and an address
   in the model's own words is left out.
   A news or dated search that finds nothing that fits looks once more at pages of any date, by itself, and says so.
4. **Ranking happens on this computer:** reciprocal rank fusion over sources and wordings, weighed by how much of the
   search the title and snippet carry, newer news first, two pages a site.
5. **Python, not TypeScript.** The approval cards, the untrusted-content fence, the private-network guard
   (`tools/pinned.py`), the private-detail check, the browser rules and the research ledger are all Python and are what
   makes web access safe. A TypeScript agent would need a second runtime in every install (Playwright's own Node copy
   alone is 44.9 MB of download on a Mac) and those guards written, tested and reviewed a second time. The time goes to
   waiting for websites, which neither language makes faster. No package is added: `httpx2`, `lxml`, `trafilatura`,
   `pypdf` and `playwright` are already installed.
6. **Tavily goes last, alone.** Enzo's own search is the default only once both have answered the same questions with
   a real AI and Enzo's own did at least as well. From then on Tavily gets no query and its saved key is only kept to be
   signed out of; `ENZO_SEARCH=tavily` is the way back. Its code, sign-in and docs leave after that, in a change of their
   own.

## Consequences

- A search reaches a few public sites instead of one company. Each sees only the query and the computer's address, as
  any visitor's. The check for private details covers every wording.
- GDELT asks to be named wherever its data is used: a news result says it was found through GDELT.
- Several sources can fail on their own. A search says which did not answer, and fails only when none did.
- Answers' shapes come from each site's documentation. They are checked live on Atishay's Mac, not in CI.
