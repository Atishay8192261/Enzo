# ADR 0134: One model leads the chat and hands reading to a lighter one

- **Status:** Proposed (2026-12-30). Atishay: on Auto every kind of task goes to a model that suits it, saving tokens and
  time without losing quality. Real AI: NOT TESTED until the comparison below has run on his Mac.
- **Amends:** ADR 0133 (never down: now also down, for reading only; a long message), ADR 0028 (a helper the reply waits
  for), ADR 0032 (a workflow step's model), ADR 0040 #7 (tools that load keep the cache on a ChatGPT plan too)

## Context

In a job of many steps most tokens are reading. A page of 5,000 tokens costs 0.25 credits on GPT-6.2 Sol and 0.013 on
GPT-6 Luna. But a cached prompt belongs to one model, so changing the chat's model in the middle pays for all of it again.

| Published | Result |
|---|---|
| [Perplexity, 158 jobs](https://www.perplexity.ai/hub/blog/collaboration-beats-routing) | strong lead with a cheap helper 53.1% at $3.32; strong alone 53.0% at $6.32; two routers 41% at about $7. With GPT-6.1 Sol leading, research lost 8.2 points |
| [Anthropic](https://platform.claude.com/docs/en/about-claude/models/optimizing-for-cost-and-intelligence) | Opus with Sonnet helpers as good as Opus alone, 31% cheaper; cheap helpers for code lost 4 points |
| [Google](https://developers.googleblog.com) (Nov 3, 2026) | word and length rules: 93.8% on known questions, 70.6% on new ones |

## Decision

1. **The chat's model stays, and hands reading over** (`have_read`): three or more pages, many mails, Drive files or
   documents. A helper on the task `reading` (`fast`) does it in a chat of its own, and the same reply goes on from its
   report. Up to four at once.
2. **It can only read.** One source each: the web, or mail, or Drive, or files. It gets its brief and nothing Enzo
   remembers. A call that would show a card does not run; its report says so. The report is outside content, and only the
   pages Enzo's code saw it open count as known addresses (ADR 0104).
3. **Everything else stays with the leading model:** plain chat, memory, writing, code, calendar, sending, deleting. A
   light model alone broke a diet more often in Enzo's own tests.
4. **Only where it pays:** `have_read` is offered when the chat's company has another model for reading, never a stronger
   one. With one model, or one the user picked, that model does everything, helpers too.
5. **It stays with the chat's company.** A reader that gets no answer goes on with the leading model.
6. **A workflow step whose tools only read** is `reading` too; the step that writes is not.
7. **Length is not difficulty:** a long pasted text goes to the usual model. `long_message_chars` can bring the old rule back.
8. **Tools that load join the chat where they load** (`late_tools`, OpenAI's `additional_tools`), so opening a toolbox no
   longer makes the next call pay for the whole prompt. If OpenAI refuses it, Enzo uses the list as before.

A company is data only: its models with their tiers in `brains.toml`.

## For and against

- For: no extra call to choose, and the main chat keeps its cache. Worked out from counted requests: 12 pages of research
  6.3 credits before, 2.0 after; 20,000 tokens of mail 2.0 before, 0.8 after; making a file 1.1 before, 0.7 after.
- Against: a light model may misread, and the leading one checks only what decides the answer. A reader starts cold.
- Not done: easy questions on the light model (it cannot see that an answer needs an allergy). The comparison tries it.

## How to verify

`cd server && uv run python -m tests.auto.compare --jobs question split allergy mail web many long files coding browser`
runs 11 everyday jobs on Auto and on Auto before, the easy ones on Luna, and the reading ones with Terra as the reader.
Each is checked for its answer, tokens, cost and time. A kind of job that loses quality goes back to the leading model.
