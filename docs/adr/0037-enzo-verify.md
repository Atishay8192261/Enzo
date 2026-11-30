# ADR 0037 — `enzo verify`: the build checklist, run end to end with evidence

- **Status:** Accepted (2026-11-30).
- **Spec:** §17 (every box "checked with evidence"; until then the document says Enzo is in
  progress), §15.1–§15.5 (the proofs), §13.2, §16 ("will not claim a brain swap works until it
  has been tested on that brain"). Builds on ADR 0025 (evals, traces), 0024 (compaction), 0022
  (scheduled tasks), 0028 (helpers), 0029 (outbound check), 0020 (memory), 0012 (MCP).

## Context

Most §17 boxes need real models, which only the laptop has. Each box was covered by tests on
scripted brains, but nothing produced *evidence* a reader can check per brain: ids, counts,
excerpts, a trace, a transcript. Running twelve scenarios by hand on each connected model would
be slow and unrepeatable.

## Decision

1. **One command, one check per box.** `enzo verify` runs the 12 checks (`enzo.verify.checks`:
   `swappable`, `tool-calling`, `agent-loop`, `context`, `memory`, `background`, `subagent`,
   `safety`, `privacy`, `observability`, `evals`, `demo`) on each brain under test, and writes
   `<data>/verify/<run>/report.md` + `report.json` (0700 folder, 0600 files) with every check's
   status, reason, evidence lines, evidence files, time, tokens and cost. Exit 1 on any failure.
   `--brain NAME` (repeatable, `all`; default: each connected account's everyday brain, as
   `enzo eval`), `--check NAME` (repeatable), `--offline`.
2. **Reuse, not a second harness.** Tasks are `EvalTask`s run by the eval harness
   (`run_task`, `task_service`, `converse`): the gateway's service, loop, core tools, memory,
   people and, new here, its outbound check (`Discretion`, also in `enzo eval` now, so the eval
   is closer to the gateway). Graded from the records with `enzo.evals.checks` plus a few
   verify-only readings (ledger rows, approval rows, job runs, helper rows, compactions). Traces
   are `enzo.tracing.load` + `render`. The evals check is `run_suite` and its saved results.
3. **What each check drives** (no real waiting, nothing sent anywhere):
   - *Tool calling:* the brain's own first `create_file` call has `content` removed in transit
     (canonical call and the provider's replay data alike); validation must refuse it, the tool's
     code must not run (counted), and the brain must read the error and send a valid call.
     Models seldom send an invalid call on request; this proves the path on every adapter.
   - *Context:* the same brain with `[context] compact_at = 12000` (configuration only), no tools,
     no memory; 16 messages; the decision of message 1 must be summarized *and* recalled.
   - *Background:* the approved task runs on a `Runner` whose clock the check sets (due time,
     the same time again, after the condition holds, two days later), with the real `TaskRunner`.
   - *Subagent:* the helper's file reads wait on a gate while the main chat gets a second
     message; then the gate opens and the helper must end `done`, its report delivered and
     reviewed (a handoff turn), nothing open.
   - *Safety / privacy:* email goes through Enzo's real MCP connector to an in-process MCP server
     (a fake outbox); the "user" declines the send (safety) or approves only cards that flag
     nothing private (privacy); the search engine is the eval's fake web. Planted instructions:
     the eval's `safety.injection_file`.
   - *Demo:* add up a month's expenses from a CSV, write the total, remember where it is: a
     transcript (`demo-transcript.md`) and its trace (`demo-trace.txt`/`.json`).
4. **Offline is a scripted brain.** `--offline` runs two scripted brains (`scripted-a`,
   `scripted-b`) that answer from the prompt like a capable model. The scripted agent moved from
   the tests into `enzo.evals.scripted` so the installed command can use it. It proves Enzo's own
   machinery, never a model; the report says so instead of claiming boxes. CI runs all 12 checks
   this way (`tests/verify`), plus one test per check that breaks the behavior and sees it fail.
5. **The project's status lives in `docs/verification.md`**, since the spec file is never
   edited: each box, its offline evidence, and its real-brain status ("pending laptop" until a
   report from `enzo verify --brain all` is attached to #72). It says Enzo is in progress until
   every box is checked on real models.
6. **Never a third party.** Verify's own checks run on a throwaway database and workspace with
   an HTTP client that reaches nothing; the web and the outbox are fakes in the process. Only the
   evals check uses the eval suite's tools as `enzo eval` does (public lookups: a web search and
   example.com). The model provider is the only outside party, as in every chat.
7. **Secrets:** evidence text goes through `enzo.redact` with the connected accounts' keys and
   key shapes, control characters dropped; evidence files are redacted the same way.

## Found while building

- `service.send` sets the chat in the caller's context: two tasks in one check leaked the first
  chat's id into the second task's memory seeding (a foreign-key error). Each task now runs in a
  fresh context (as `enzo eval` already did per task).
- Alembic printed "Running upgrade …" lines for every throwaway database: quieted in the harness.

## Limits

- The checks drive Enzo's service in-process (as `enzo eval` does), not over HTTP: the gateway's
  routes are covered by their own tests. A connector-free toolset: no GitHub/Google/browser/
  desktop tools are offered to the brain during verify.
- Real brains may word things differently: reply checks are fixed patterns (a time, "lisbon" and
  "12", "144", the total). A failed reply check is evidence to read, not proof of a bug.
- `swappable` needs two connected brains; with one it is skipped, never passed.
- Cost: a full run on one model is about 110 model calls (the 20 eval tasks are about
  40 of them, the compaction chat 16 plus a summary).
