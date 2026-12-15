# ADR 0055 — Spending: what Enzo spent, across every chat

- **Status:** Accepted (2026-12-05).
- **Spec:** §13.2 ("tokens and cost per task, per brain"; "Cost model"), §1.3.5 (an unknown price is never $0).
- **Inspiration:** Hermes Agent's `/insights` (usage across sessions): one place that says where the money went.
- **Builds on:** ADR 0003 (cost accounting), 0013 (ChatGPT plan billing), #92 (`brain_calls.api_cost_usd`).

## Context

Each reply and each chat already said what it cost (#49). Nothing said what Enzo spent in a day or a month, which
model or chat cost most, or how much it spent on its own (scheduled tasks, watches, helpers). Users bring their own
accounts, so that is the question they ask first when a bill arrives.

## Decisions

1. **No new table.** `GET /usage?zone=&days=` reads the `brain_calls` ledger (`Store.calls_between`), each call with
   its chat's title and whether the chat's first message came from the user. `days` is 1..90 (default 30).
2. **Days end at the user's midnight.** The app sends its own zone (an unknown zone is a 422, never a silent
   fallback); the window starts at midnight `days - 1` days ago there. Today and the last 7 days are counted in the
   same zone.
3. **Honest money.** `cost_usd` adds only calls priced from a published price. A call without a known price is
   counted apart (`unpriced`). Calls on a ChatGPT plan cost nothing per token: they are counted as `plan_calls`,
   with what an API key would have cost (`plan_estimate_usd`) beside them, never added to the dollars.
4. **"On its own" = a chat Enzo started.** A chat whose first message is not the user's (a schedule, a watch, a
   helper's brief, a handoff) counts as Enzo's own. A deleted chat's calls stay in the totals as "A deleted chat".
5. **Ranked by what it would cost.** Models and chats are ranked by dollars plus the plan estimate, then tokens; the
   8 chats that cost most are listed. Chats never shown by name (temporary, deleted) are one row per kind ("3
   temporary chats"), listed beside those 8, never in place of one. The totals count every chat.
6. **Pure aggregation.** `enzo.gateway.spending.spending(calls, now, tz, days)` is a pure function over the rows,
   tested without the shared test database; the store query is tested once with its own far-future rows.
7. **Worded once.** `@enzo/chat` `spendWords`, `spendTokens`, `dayWords` say the same in both apps: terminal
   `/usage`, web Accounts → Spending.

## Not done

- **A spend cap** (pause background work over a daily amount) is Atishay's decision; images and videos already have
  one (ADR 0045).
- Tool API costs (Tavily, transcription) are not in this view: voice notes and media keep their own ledgers.
