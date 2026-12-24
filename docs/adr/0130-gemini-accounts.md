# ADR 0130 — People can connect Gemini

- **Status:** Proposed (2026-12-24), for 0.4.2. Atishay asked for it that day: keep Grok and Kimi, and add Gemini. It
  waits for a real run on his key, a security review and his yes to the new words.
- **Spec:** §1.3.1 to §1.3.5, §8.2. Follows ADR 0009 (accounts) and ADR 0010 (tiers and routing).

All of Google's pages below were read on 2026-12-24.

## Decision

1. **Gemini is one more provider in `brains.toml`**, so Accounts, `/login`, the model picker, Auto, the budget, images,
   helpers and scheduled work treat it like the others. The account is `gemini`; `google` stays Gmail, Calendar and Drive.
2. **One model a tier:** Gemini 3.5 Flash-Lite (fast), Gemini Helium (balanced), Gemini 4 Neon (powerful). Google's
   "Choosing a model" page points 3.8 Flash and 4 Hydrogen to Helium, and names Neon for complex work. From January 1
   Helium costs what 3.8 Flash will. Carbon costs a third more than Neon and is made for runs of hours: left out.
3. **It takes a key, because there is no sign-in Enzo may use.**
   - *Google's "AI Ultra in coding agents"* is the one-click sign-in: the plan pays. It is a pilot until 2027-01-09, for
     seven named apps, personal Ultra subscribers only. Another app must apply and accept Google's partner terms, and
     what is sent falls under the terms of the free service (point 4). Google asks people to connect again every 7 days.
   - *Ordinary OAuth* works for the Gemini API, but each person needs a Google Cloud project with the API switched on, and
     the sign-in asks for `cloud-platform`: all of their Google Cloud. That is more steps and far more access than a key.
4. **Enzo asks for a key with billing on, and says why next to the box.** With a free key, people at Google may read what is
   sent and Google may learn from it; its terms say not to send personal information that way. They allow only paid use for
   people in the EEA, Switzerland and the UK. Google's rules for Gmail, Calendar and Drive data forbid sending it on to
   train a model. Enzo can't tell a free key from a paid one when it is connected; a refusal that names the free tier is
   said in plain words.
5. **`store: false` on every request.** Since 2026-10-26 Google keeps the requests of new paid projects for up to 55 days
   by default.
6. **An announced price has its day** (`later` in a brain's pricing). From 2027-01-12 Google charges 1.25x for input that it
   writes to its cache and has no field that says how much that was, so Enzo then counts all new input at that price: at
   most a quarter of it too high, never too low. Google doesn't say whether this covers Helium; Enzo counts as if.
7. **A reply that ends with nothing in it is a failure** (Google's `MALFORMED_FUNCTION_CALL` and the like), so the
   usual fallback runs and nobody sees an empty bubble.

## What it can't do

- Make images or videos: Enzo's makers are OpenAI and xAI. Google has models for both; not asked for.
- Voice notes and recordings: they need an OpenAI key, as before.
- Load tools without paying for the prompt again (`tool_search`): Claude and GPT only.
- Skip the cache for a request that holds Google Maps content (ADR 0080 #9). Google's switch for that starts on 2027-01-12.

## How it was checked

- Google's API answers a request it can't read before it looks at the key. Enzo's own full requests (12 to 19 tools, a tool
  loop, an image, a chat begun on another model), sent with a made-up key, all reach "API key not valid". A made-up field
  is refused. This proves the fields, not the replies.
- `tests/app/test_gemini.py`: connecting on the real Accounts page, then chat, a tool and an image on each model, on the
  real gateway and database with a scripted Gemini.
- **Real Gemini: not tested yet.**
