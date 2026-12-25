# ADR 0123 — A task's or watch's chat stops growing for the model

- **Status:** Accepted (2026-12-23), from the engineering gaps Atishay asked for the same day.
- **Spec:** §5.2 (context), §1.3.5 (budget), §9.3, §9.4. Builds on ADR 0022, 0024, 0031 and 0040.

## Context

A repeating task, a watch and a panel each run in one chat of their own, and every run sent that whole chat again, up to
`compact_at` (150,000 tokens). Measured on a real gateway with a scripted model (a task that reads one file and reports,
o200k tokens over the run's two model calls): run 2 sent 21,780 tokens, run 30 42,326, run 200 167,114. An hourly task
reaches run 200 in 9 days. Provider caches do not help one that runs less often than they last (about 30 minutes).

## Decision

1. **The two newest finished runs stay whole.** "Compare with last time" works from what was really read.
2. **Older runs become one short record:** what each reported, 400 characters at most, 8,000 in all, newest kept. It
   goes in Enzo's own voice, as the replies did: outside words a report repeats gain no authority.
3. **Toolboxes stay loaded.** The older runs' `load_tools` steps stay, so no run pays a call to load them again.
4. **What the user and Enzo say to each other in that chat stays whole.** "From now on, in euros" is never dropped.
5. **Told, not hidden.** The model is told how many runs are left out, and to say so when it needs one.
6. **Only what is sent changes.** It is a part of `build_view`: the chat keeps every run, for the user and for search.
   It reads who sent a message from the context the message carries, so the same chat always gives the same prompt.

## Consequences

- Run 200 of the same task sends 27,160 tokens instead of 167,114; all 200 runs together 5.4 million instead of 18.8 million.
- **A task remembers less.** After about 20 long reports or 60 one-line ones, the oldest are gone from what it sees. A
  task that must never repeat itself over months needs a file or a memory to keep its list in.
- The start of the chat changes with each run, so a task that runs every few minutes no longer finds its older runs in
  the provider's cache; the instructions and tools still are. Below about run 10 it sends about the same as before.

## Why not

- **A lower `compact_at` for runs:** a summary costs a model call, and it is written again as the chat grows.
- **A new chat per run:** nothing to compare with, and the user would lose the one place that holds the task.
