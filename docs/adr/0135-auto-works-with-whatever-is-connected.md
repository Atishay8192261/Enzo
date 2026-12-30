# ADR 0135: Auto works with whatever is connected, and a chat stays with its company

- **Status:** Proposed (2026-12-30). Atishay: Auto chooses from whatever a person has signed in to. Scripted only: models
  are data here, and none is asked anything.
- **Amends:** ADR 0010 decision 3 (which company a chat goes to) and its consequence that Grok or Kimi take everyday
  questions beside a company that has a middle model

## Context

The table of ADR 0134 names kinds of strength, not models, so it holds for any company. Checking it for each set of
accounts found two gaps:

- A chat's company came from its id and the number of companies connected. Signing in to a second one moved old chats to
  it: the whole chat read again, and the earlier model's thinking lost.
- With ChatGPT and Grok, half of all new chats asked Grok's strongest model everyday questions.

## Decision

1. **A chat goes on with the company that answered it last**, however many are connected since, and also when another one
   has a stronger model for the task. A stand-in for a company that was down does not count. A fork starts with the
   company of the chat it was made from. Signed out: it goes on with who is left.
2. **A new chat starts with a company that has a model of just the strength the task asks for**, spread evenly among those
   by the chat's id. A stronger model stands in when no company has one, a weaker one only when nothing else is there.
3. **A company is only data.** Models with a tier in `brains.toml` are enough. One model does everything, with no helper.

## Consequences

- `tests/brain/test_any_company.py` holds one row per set of accounts: ChatGPT, Claude, Gemini (as data), Gemini on a key
  without its strongest, Grok, Kimi, one local model, two, a plan without a model, two companies, a sign-in added or lost.
- An account can list a model and still refuse it: a turn then goes back to the model that led it (ADR 0133, 0134).
- NOT TESTED on real AI: Claude, Gemini, Grok, Kimi.
