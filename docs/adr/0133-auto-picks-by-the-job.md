# ADR 0133: Auto picks the model by the job, and goes up when the job fails

- **Status:** Proposed (2026-12-29). Atishay: Auto must choose "whichever model is needed for the task", done the way big
  engineering companies do it, not by guess. Real AI: NOT TESTED until the comparison below has run on his Mac.
- **Amends:** ADR 0010, decision 6 (one task for the whole turn)
- **Amended by:** ADR 0139 (#4 holds for every job and model; #7 is replaced)
- **Spec:** §1.3.3 (routing by explicit rules, logged), §1.3.4 (never a weaker model in silence), §1.3.6 (the user's pick)

## Context

Auto looked at the length of the message and nothing else: GPT-6.2 Sol, or Astra above 20,000 characters, for the whole
turn. It never used what the job was, and never moved when a job went wrong. Enzo also did not list GPT-6.1 Terra, which
OpenAI makes for "precise computer use".

What others publish (read 2026-12-29):

| Who | Picks by | Changes model when |
|---|---|---|
| [Cursor](https://cursor.com/blog/how-cursor-router-works) | task category, recent tool calls, a trained score | per turn; counts lost caches as a cost |
| [GitHub Copilot](https://blog.github.com/ai-and-ml/github-copilot/getting-more-from-each-token-how-copilot-improves-context-handling-and-model-routing/) | the task (small trained model), live health | only "at natural cache boundaries" |
| [Augment](https://augmentcode.com/blog/augment-prism-model-routing-to-reduce-cost-and-maintain-quality) | a small planner model | before a user turn, if the gain beats the lost cache |
| [LangChain](https://www.langchain.com/blog/how-to-build-a-model-router-in-the-harness) | the first message, a classifier | once per thread |
| [Microsoft](https://learn.microsoft.com/en-us/azure/foundry/openai/concepts/model-router-how-it-works) | the whole request, tools included, a trained model | per request, or stays while good enough |
| [SWE-Router](https://arxiv.org/abs/2607.00053), [FrugalGPT](https://arxiv.org/abs/2305.05176) | what happened in the first steps | goes up when the cheaper model will not do |

## Decision

1. **The job is the toolbox** (`routing.jobs`). The model has read the message and opens "computer": that is a free and
   exact classification. No model is asked, and none is trained: one user gives nothing to train on.
2. **It changes at a cache boundary.** Opening a toolbox changes the tool list, which is part of the cached prompt, so that
   cache is lost whether the model changes or not. A follow-up message starts on the model the last job ended with.
3. **Terra for laptop jobs** (`routing.made_for`), when the account has it; else the provider's usual balanced model.
4. **Up when it fails** (`routing.trouble`): 3 failed steps with none working between them make the job "hard", which is
   the strongest tier. Looking again, scrolling or opening the app again do not end the count. It stays up for the turn.
5. **Never down.** A job never gets a weaker tier than the message alone would.
6. **The chat stays with its company.** Auto moves only between models of the provider that has the chat, also when
   others are connected. A model it moved to that gives no answer (not on the account, a limit, an outage) before its
   first word is left for the one before it, and not tried again in that turn. The usual route keeps its stand-in.
7. **The user's pick is never changed.** When it ends a job failing or out of steps, Enzo says so after the reply and
   names a stronger one their account has.
8. **All of it is read from the messages** (`enzo.agent.auto`), so a turn that waited for a yes goes on as it was.
9. Every change is logged (`auto.task`: from, to, why), and the ledger's task says "computer".

## For and against

- For: no added call or wait; a hard job gets a stronger model on evidence, not on a guess.
- Against: the first reply of a laptop job still comes from Sol. Going up costs one full read of the chat on the new model.
  A step can fail for a reason no model can fix (the network is down), and Auto then goes up for nothing, for that turn.
- Not done: a cheaper model for easy questions. LangChain stopped its test of the fast model alone within a day over
  quality, and it is the opposite of what was asked. It would save plan use; the comparison can show whether it is worth it.

## How to verify

`cd server && uv run python -m tests.auto.compare` runs 13 real jobs (5 anywhere, 8 on a Mac's own apps) on Auto before,
Auto now, Luna, Terra, Sol and Astra. Each is checked by the file, folder or window it left. The table decides `made_for`,
`jobs` and `failed_steps` in `brains.toml`.
