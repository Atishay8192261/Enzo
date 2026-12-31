# ADR 0136: Changing the model in a chat keeps the chat

- **Status:** Proposed (2026-12-30). Atishay: "when they choose the next model, it smartly gives it all the context".
  Scripted only; the run with real AI is `tests/auto/change.py`.
- **Amends:** ADR 0033 #4 (an earlier image no longer closes the chat to a model that cannot see), ADR 0024 (a smaller
  stand-in no longer makes the chat smaller), ADR 0002 (ids of calls another model made)

## Context

A chat could change its model already. The new one gets every message, tool call and result; the old one's hidden thinking
stays with its company, and OpenAI and Claude drop thinking their next model cannot use without an error
([OpenAI](https://developers.openai.com/api/docs/guides/reasoning),
[Claude](https://platform.claude.com/docs/en/build-with-claude/preserved-thinking)). Tests of what the new one is really
sent found six ways it failed or lost something:

| Found | Now |
|---|---|
| One earlier photo made every message fail on a model that cannot see | It gets a line in the photo's place, and goes on from what was said. On Auto too the chat stays with its company for an old photo. A photo sent now is still refused before anything is saved |
| A call id like Kimi's `functions.look:0`, or one used twice, is refused by Claude | Such an id gets a valid one, the same each time |
| A reply that held only hidden thinking went to Claude empty, which it refuses | It is left out |
| After a sign-in with another OpenAI account, its old hidden thinking can be refused, and so every message | The chat goes once more without that thinking; the words and results stay |
| The old model's hidden thinking was counted for a model that never gets it, so a small one summarized too early | Only what is sent counts |
| Beside a company with a smaller window (Grok's is not published, so 128,000 is assumed), ChatGPT and Claude chats were summarized at about 74,000 tokens, not 150,000 | The chat's own model decides. A stand-in too small for it is not asked |
| A small local model wrote its summary in the wrong form, and the message was not sent (real AI, gpt-oss 20B, twice) | It hears what was wrong and tries again, three times in all. If none can be used and the chat no longer fits, the older part is stored whole and the model is told where, so the chat goes on |

Already right, now tested: a waiting yes runs once, as its card showed it, and the new model goes on; a change while Enzo
works starts with the next message; back on Auto the chat stays with the company that has it; a much smaller window gets
one summary of the older part and the newest messages as they were.

## Consequences

- The new model reads the whole chat once at its full price: 60,000 tokens cost 3.0 credits on GPT-6.2 Sol, 0.15 on each
  message after that. A summary first would still cost about 2.2 (the newest 30,000 stay as they are), and it loses words. So the whole chat goes.
- `invalid_encrypted_content` is known from others' reports, not seen in Enzo.
- Real AI (ChatGPT and gpt-oss 20B): 7 of 8. The local model wrote objects where texts belong, three times; since then such a summary is read. That is NOT TESTED on real AI. Claude, Gemini, Grok and Kimi cannot be tested now.
