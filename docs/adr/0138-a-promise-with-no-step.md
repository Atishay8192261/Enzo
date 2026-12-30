# ADR 0138 — A job that a reply only claimed gets done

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

So: go by the record of steps, ask the model to act, then for another route, and never force a call. Atishay
(2026-12-30): "Enzo should be working on the task and deliver results rather than saying them to ask the query again."

## Decisions

1. **One place decides** (`_look_again`): the reply ends the turn with words, no step that changes something was tried in
   the turn, and some tool could have changed something. A tool that only reads, does not exist or got wrong arguments
   did nothing. No words are matched in the reply, so it works in any language.
2. **Never** at a question (it ends with a question mark, in any script): a weak model would take the check for a yes.
   Never in a turn that read a page or a mail: its words must not gain a step. Never after a no, nor after a step that may
   have gone out.
3. **Two tries a turn,** unseen by the user and not kept in the chat. First: do it now. If the model says NOT DONE, or only
   looked something up and claims it again: go through every tool and toolbox and take another route.
4. **A call runs like any other,** with its card, inside the turn's step limit. The reply after it is the result. A step
   that changes something shows its card first, also when it normally has none, if the chat holds outside content or an
   earlier turn tried a step of that kind: it may not be the user's wish, or be done already.
5. **No route left:** the model says in the chat's language what stands in the way and what would clear it, under its first
   reply. With no reason from it, Enzo says: "This isn't done. The AI model found no way to do it; a stronger one might."
   Nobody is told to ask again.
6. **Only a local model** (`BrainConfig.local`). The false replies were seen there only, and there a call costs no money. No
   setting. No other model is asked when it fails. A false promise by any other model still stands, as before: if the
   `--own` run of `tests.second_look.check` finds one on ChatGPT, the tries go on there too.
7. **A step that ran and failed is not handled here** but by the retries of failed calls, a change of its own. The two never
   act on the same reply, except after a call to a tool that does not exist or with wrong arguments.
8. **Stop** ends a try at once. The reply stands, or the turn is stopped when the model had said that it is not true.

## Measured (scripted AI)

- 62 replies in 10 languages, through the real service, tools and database (`tests/second_look`): Enzo asked about 39 of
  44 normal ones, changed none, and all 18 false ones were done (15) or explained (3).
- A try sends the prompt again: about 8,200 tokens by the local estimate. One for a normal reply and for a job then done,
  two when no tool fits.
- Seconds: not known. `python -m tests.second_look.check` prints them, and how a real model answers.

## Trade-offs

- On a local model the chat stays busy a little after almost every plain reply.
- A wrong alarm can only be a step nobody asked for, or a needless line; steps that need a yes still ask.
- Missed: "Saved! Anything else?", a claim after reading a page in the same turn, a model that answers OK to its own claim.

## Rejected

- **Phrases** ("I'll", "saved"): one language, and drafts, stories and how-tos are full of them.
- **A small separate prompt for the judge:** it pushes the chat out of a local server's prompt cache.
- **Forcing a tool call:** the model must then do something, also when nothing was asked.
- **For every model:** it doubles the calls of plain replies where no false reply was seen.
- **"Not done. Ask again to retry.":** it hands the job back to the user (Atishay, 2026-12-30).
