# ADR 0004 — Agent loop, approvals and prompt order

- **Status:** Accepted
- **Date:** 2026-11-17

## Decisions

| # | Decision | Why |
|---|---|---|
| 1 | `run_turn` is an async generator of events (`TextDelta`, `ToolStarted`, `ToolFinished`, `ApprovalNeeded`, `TurnDone`) and always ends with one explicit stop reason. | Clients stream it as-is (§3 step 4). Stop conditions are explicit (§4.2): final answer, approval pending, max steps, refusal, truncated, brain failure, over budget, cancelled. |
| 2 | All tool calls in one reply are independent and run concurrently; their results return in one tool message, in call order. Dependent calls wait for the next step. | §4.2 parallelism; Claude also needs all results of a turn in one message. |
| 3 | Approval id = hash of the tool name and its exact validated arguments. No decision, no execution; a "no" goes back to the brain as a declined result. | §12.2 / §12.3: approval covers only the exact action and content; changed content asks again. |
| 4 | The returned history is always consistent: tool calls at its end are executed first on the next run; calls from a cut-off reply are answered with "not run". | §6.1 resume after interruption without re-asking; a truncated tool input is never executed. |
| 5 | Prompt layers follow §3 step 3 literally: system, developer, retrieved memory, history, user message; tools as API parameters; tool results appended by the loop. | The spec fixes the order. |
| 6 | A call with the same name and arguments (compared as parsed JSON) as one that failed earlier in the same turn, with no step working since, is not run: it is answered "not run" with the earlier error and a nudge to change the arguments, use another tool or tell the user. This is decided before the approval check, so a repeat never asks again. Timeouts and stops do not count; a step that worked in between (a file made, a fix applied) lets it run. Calls from one reply run together, so a sibling that worked does not count as a step in between. A call refused because its toolbox was not loaded yet is not a failure to repeat once the tool is offered: calling it again is what that answer asks for. Likewise an exact action the user said no to in this turn is answered "declined" without a new card, compared by validated arguments with sorted keys (`5` and `5.0` are one action, and so are a connector's fields in another order); a changed action asks, a tool with a `prepare` step always asks again (the same button can place a changed order), and a new message from the user starts afresh. (Added 2026-12-15.) An error in a service's own words comes fenced (ADR 0104) and counts too; the answer never repeats its words (2026-12-24). | §14 "tool loop" and "approval fatigue": the brain repeats the same failing call, or asks again for what the user just refused. Each repeat spent a step and, for gated tools, an approval card, and could only end the same way. Max steps (§4.2) stays the backstop. |
| 7 | A reply with no words, no call and no step before it is dropped and asked for once more. Empty again: the turn ends as a failure (`no_answer`) that says nothing was done. After a step, an empty reply ends the turn as before: some models report together with their last step. | Shown as an answer, an empty reply looks as if the request was done: a local model twice only thought about setting a reminder, and nothing was set. Once, never in a loop (§1.3.4). |

## Trade-off to revisit

Decision 5 places per-message memory *before* the history. Claude and OpenAI cache prompts by prefix,
so memory that changes every message invalidates the cached history each turn: correct, but more
expensive. Moving memory after the history keeps the cache warm. That is a one-line change in
`compose_prompt`, held back because it departs from the spec's stated order.
