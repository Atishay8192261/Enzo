# ADR 0032 — Workflows: repeatable plans in code, each step a helper

- **Status:** Accepted (2026-11-30).
- **Spec:** §9.6 (deterministic, repeatable multi-agent automation; the plan lives in code;
  versioned, logged, stoppable; each step records its input, output and agent; verify: the same
  workflow twice on the same input gives the same steps and logs), §9.5 (children inherit safety,
  closing stops, resuming restarts from where it stopped), §9.2 (recovery after a restart),
  §12.2 (other agents' reports are data), §13.2 (logging).
- **Builds on:** ADR 0028 (helpers: a step is a helper), ADR 0022 (scheduled tasks start runs),
  ADR 0014 (approvals), ADR 0019 (logs), ADR 0025 (deterministic checks).

## Decision

1. **A workflow is a Python definition** (`enzo.workflows.definition`): a name, a title, a
   `version`, inputs (text or a list, required or with a default) and steps in order. A step has
   a brief template, a title, the only tools it may use, the tools that always ask first in it
   (`ask`), a reply limit, and optionally `each`: a list input it fans out over (one helper per
   item, `parallel` at once, under the helpers' own cap). Templates fill `{input.x}`, `{item}`
   and `{steps.y}` (an earlier step's output, **fenced** as another agent's data) in one pass:
   filled-in text is never read as a template again. A definition that cannot run (an unknown
   placeholder, a later step's output, a list it cannot fan out over, `delegate` or a workflow
   tool in a step, `ask` outside its tools) is refused when it is made, never mid-run.
2. **Versioned.** `fingerprint` is a hash of the whole definition. Every run stores the name,
   version, fingerprint and the definition itself; a resumed run follows the plan it started
   with. A test pins each built-in's version and fingerprint: a changed definition fails it until
   its version is bumped (as the eval suite's `FINGERPRINT`).
3. **Each step is a helper's turn** (`Subagents.start_step`): its own chat, its brief as the
   first message, saved step by step, picked up after a restart, stopped by Esc. The helper row
   carries `step_id`, its `tools`, `ask` and `max_steps`; the turn runs on a registry view
   (`ToolRegistry.only`) holding just those tools, so any other call is an unknown tool and never
   runs, and the `ask` tools wait for approval there. Every other rule holds: outside text is
   fenced, the outbound check runs, a gated action waits for the user in the step's own chat.
   A step's report goes back to the workflow, not to a chat: no review turn, no helper notice.
   Steps cannot hand work on (no `delegate` in an allowlist, and `start` refuses from a step's
   chat).
4. **The runner is code, driven by records** (`Workflows`): it hears every helper
   (`Subagents.listen`) and, after each change, reads the run's rows and starts what may start,
   or ends the run. A fan-out step's failed items are named to the next step; a step with no
   item done ends the run (failed, or interrupted). The result is the last step's output.
5. **Logged step by step.** Each step row records its input (the brief as sent), output, status,
   the agent (brains and models that answered, from the ledger), model and tool calls, tokens,
   cost and time. Log lines carry numbers only: `workflow.start` (name, version, fingerprint,
   steps), `workflow.step`, `workflow.step_done` (outcome, calls, tools, tokens, cost, ms),
   `workflow.waiting`, `workflow.resumed`, `workflow.refused`, `workflow.done`.
6. **Stoppable.** Stopping a run closes it, skips steps not started and stops its running steps'
   helpers at once (the model call in progress is cut off). Esc in a step's chat stops the run.
   The brain may stop only runs its own chat started.
7. **Resumed after a restart.** At start-up the helpers pick up their own work first; then each
   open run is reconciled (a step whose helper ended while Enzo was down is recorded) and goes on
   from its last finished step, said once in its chat.
8. **Reporting.** A run reports to the chat it was started from (a scheduled task's run: the
   chat the task was set in): a line when it starts, waits for an approval, picks up again or
   ends, and its result shown as a reply under the last line. The chat's brain gets the result
   once, fenced, with the next message; each new message says which runs are still at work
   (never polled: there is no tool to check on a run).
9. **Starting one:** the brain's `run_workflow` (the catalog is in its description) and
   `stop_workflow`; in the terminal `/workflows` (plans, how to start each, latest runs),
   `/run <name> <inputs ; …>`, `/runs` (a run's steps in full, each step's chat to open) and
   `/workflows stop`; `POST /workflows/{name}/runs`, `GET /workflow-runs[/{id}]`,
   `POST /workflow-runs/{id}/stop`. Scheduling uses scheduled tasks: a task whose instruction
   names a workflow starts it on each run. Starting needs no approval (as `delegate`): each step
   acts under every rule and the cap bounds the spend. A workflow that reads an account that is
   not connected says how to connect it before anything starts.
10. **Built in:** "Compare products" (read each page, then compare), "Inbox digest" (Gmail
   read tools), "Check my pull requests" (GitHub read tools, per repository). All read only.

## Why not

- **A coordinator brain following a plan in its prompt:** the plan would live in a prompt, not in
  code, and two runs could take different steps (§9.6).
- **Steps as their own turn machinery:** helpers already give chats, approvals, checkpoints,
  stop and resume; a second copy would drift.
- **Fixed fence ids for identical inputs:** a fence's id must stay unguessable; the determinism
  check compares inputs with fence ids taken out (they are ids).

## Verification

The determinism test runs the same workflow twice on the same input with a scripted brain and
compares every step (input, output, agent, tools, tokens, cost) and the workflow's log lines,
timestamps and ids aside; steps of a fan-out run at the same time, so log lines are compared
as a sorted list.

## Limits (honest)

- A step's output is whatever its model wrote: the same input gives the same steps and briefs,
  not the same words from a real model.
- The time zone a run's steps see is the one of the message that started it; after a restart
  they see none.
- A step that is running when a run is stopped (a page loading) finishes; nothing after it.
