# ADR 0138 — A reply that claims a job no step did is looked at once more

- **Status:** Proposed (2026-12-30). Real AI: not tested.
- **Spec:** §4.2 (the loop), §1.3.4 (retry once, never loop).
- **Builds on:** ADR 0004 (the loop), 0014 (approvals), 0117 (turns).

## Context

Small local models end a reply with "I'll set that reminder" or "Saved." and call no tool. Enzo took it as the answer, so
the user believed it. The instructions already forbid it; these models do it anyway.

## What others do (read 2026-12-30)

| Who | How it is found | What happens | Limits |
|---|---|---|---|
| [OpenClaw](https://docs.openclaw.ai/help/gpt55-codex-agentic-parity.md) | A turn that only states a plan and ran no tool | Asks once more to act, then says it is blocked | Opt-in, for GPT-5 models |
| [Gemini CLI](https://raw.githubusercontent.com/google-gemini/gemini-cli/main/docs/reference/configuration.md) | Asks a model who speaks next | Goes on by itself | `skipNextSpeakerCheck` is `true` by default: off |
| [Agentic](https://agentic.hexdocs.pm/Agentic.Loop.Stages.CommitmentGate.html) | "Let me…" in a reply without tools | Hides it and asks again | English phrases |
| [aidaemon](https://docs.rs/crate/aidaemon/0.9.33/source/src/agent/loop/llm_phase.rs) | A streak of promises without a call | Forces a tool call | Gives up after some: greetings and jokes stalled |
| [Halluci-action paper](https://neurips.cc/virtual/2026/173318) | Claims matched with the recorded calls | Only measures: every agent of 5 did it | The claim cannot be trusted, the record can |

So: go by the record of steps, ask once, say so when it was not done, and never force a call.

## Decisions

1. **When Enzo looks.** The reply ends the turn with words, no step that changes something was tried in the turn, and some
   tool could have changed something. A tool that only reads, does not exist or got wrong arguments did nothing. After a
   step that worked, failed, or got a no, there is no look: a second go could do it twice or press the user.
2. **Never at a question** (the reply ends with a question mark, in any script): a weak model takes the look for a yes.
3. **The look.** The same model gets the same prompt, its reply and a short note, once a turn. The user sees nothing of it
   and the chat keeps nothing of it. No words are matched in the reply, so it works in any language.
4. **What comes of it.** A call runs like any other, with its card. "NOT DONE" puts Enzo's own line under the reply. Any
   other answer, a failure or a Stop: the reply stands, and nothing is shown.
5. **Which models.** On for a model that runs on this computer, off for the rest; `second_look = true` or `false` in the
   brains file decides otherwise. A look is one more call for almost every plain reply. That costs no money on a local
   model, and the false replies were seen there only.

## Measured (scripted AI)

- 62 replies in 10 languages, through the real service, tools and database (`tests/second_look`): Enzo looked at 39 of 44
  normal ones and at all 18 false ones. No normal reply changed when the model answered OK or said its reply again.
- A look sends the prompt again: about 8,200 tokens by the local estimate, and one word comes back.
- With the look off, as on ChatGPT: no extra call, no extra token.

## Trade-offs

- Whether a real model answers the look right is not known: `python -m tests.second_look.check` measures it, one call a
  reply. A wrong alarm can only be a step the user did not ask for; steps that need a yes still ask.
- "Saved! Anything else?" ends with a question and is missed.
- A false "sent" after a step that failed is missed: the model was told of the failure.
- A model that only answers OK to its own false claim is missed.
- On a local model the chat stays busy until the look ends.

## Rejected

- **Phrases** ("I'll", "saved"): one language, and drafts, stories and how-tos are full of them.
- **A small separate prompt for the judge:** it pushes the chat out of a local server's prompt cache.
- **Forcing a tool call:** the model must then do something, also when nothing was asked.
- **On for every model:** it doubles the calls of plain replies where no false reply was seen.
