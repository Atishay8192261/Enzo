# ADR 0049 — Approve for this session

- **Status:** Accepted (2026-12-03).
- **Decision by Atishay (2026-12-03):** three choices on every card: Approve once · Approve for this session (the same
  kind of action) · Decline. Risky actions (sending, payments, deleting, `rm`, `git push`, merges) always ask.
- **Spec:** §12.2 (only the approval record counts; approval covers the exact action), §12.3. Keeps ADR 0014.

## Decision

1. **A session approval is an explicit rule, not a reused decision.** Picking "Approve for this session" approves that
   request (its row: `approved`, `scope = 'session'`) and adds a rule for the chat (`enzo.agent.grants.SessionGrants`).
   The loop (`run_turn(granted=…)`) lets a call through without a card only when its kind is in the chat's rules, read
   live (a revoke counts from the next call). Each call let through gets its **own** approval row (its own id, which
   covers its call id as ADR 0014 requires), `scope = 'rule'`, `granted_by` = the card that made the rule, written
   before the call runs (`SessionApproved` event → `Store.approved_by_rule`). Logs: `approval.session_granted`,
   `approval.session_used`, `approval.session_revoked`, `approval.session_ended` (ids and tools only, never words).
2. **"This session"** = this chat, until the user revokes it (`GET/DELETE /conversations/{id}/session-approvals`), the
   chat is deleted (moved to the trash), or the gateway stops (rules live only in memory; a restart asks again).
3. **"The same kind"**, per tool (`SessionRule.key`, from `Tool.session` or `Prepared.session`):
   | Action | Same kind = | Card words |
   |---|---|---|
   | `run_command`, `run_in_project` | the exact command text in the exact (resolved) folder | `pytest in ~/code/calc` |
   | `edit_code`, `write_code_file` | changes to the same file of the same project (each still shows in the step and git diff) | `changes to src/calc.py in ~/code/calc` |
   | `git_commit` | commits in the same project (local, never pushed) | `commits in ~/code/calc` |
   | `browser_start` | a browser task on exactly the same sites (not local-network sites) | `browser tasks on shop.example` |
   | browser leaving the task's sites | opening pages on that site (not local-network sites) | `opening pages on other.example` |
   | `computer_start` | a computer task in exactly the same apps | `using Notes` |
   Everything else asks every time: deleting files, scheduling tasks and watches, granting a project, media (spends
   money), raising the media limit, every connector action (email, calendar, GitHub, all sending or posting), saving
   playbooks, and the risky browser and computer steps (buying, sending, a password, deleting).
4. **Risky always asks, and the card says why.** A command that deletes, sends/posts, pushes, pulls/merges, publishes
   or switches user never gets a rule (`enzo.tools.risky.risk`: any word anywhere, also inside a quoted command, naming
   `rm`, `git push`, `curl`, `mail`, `gh`, `sudo`, `publish`, `--delete`, `--hard` …; errs towards asking). Anything
   the privacy check flags (ADR 0029) has no rule either ("it includes a private detail"). Every card still shows all
   three choices: on such a card the session choice is **disabled, with the reason** (`always_asks`: "deletes",
   "pushes", "sends something", "it spends money", "it starts work on its own later", …, from `AlwaysAsks` in a
   prepare step or `Tool.always_asks`; a generic line otherwise). The decision endpoint refuses `scope: "session"` for
   it (409).
5. **API:** `approval_needed` and `pending_approvals` carry `session` (the words, or null) and `always_asks`; `POST
   /conversations/{id}/approvals/{aid}` takes `{"approved": true, "scope": "session"}`; a new SSE event
   `session_approved` `{id, tool, words}` comes before the step it lets through. Migration 0023 (down_revision 0022;
   renumbered on landing) adds `approvals.session`, `scope`, `granted_by`.
6. **Apps.** Terminal: `y` / `s` / `n` + Enter (the `s` line shows the rule, or "not available, always asks (why)"),
   a line "Approved for this session: …" in the chat when made and before each step it lets through, `/approvals`
   (`revoke <n>` / `revoke all`). Web: Approve once · Approve for this session (disabled with the reason) · Decline,
   and an "Approved for this session in this chat" list with "Ask again". Telegram: three buttons
   `a:y|s|n:<approval id>:<chat>` (64 bytes) when a rule is offered, else two and the reason in the card; the draft
   says "(approved for this session)"; `/approvals` lists them with "Stop" buttons (`r:<rule id>:<chat>`).

Retrying the same card with the same decision and scope returns success. Enzo keeps the recorded
decision and leaves revoked session rules revoked. A different decision or scope is a conflict.

## Consequences

- A command's text decides; a script it runs can still do anything. The first run always shows the exact text.
- Reopened chats do not show the "approved for this session" step lines (they come from the live stream); the
  approvals table has each one.

## Note (2026-12-17, spec audit)

"A script it runs can still do anything" left one gap: Enzo edits files in its folder without asking, so after the
user approved `sh build.sh` for the session, Enzo could rewrite `build.sh` and run it again unasked. A command's
session rule now also covers the files inside its folder that the command names (`build.sh`, `tool.py`,
`--config=ci.toml`), by their contents (SHA-256) at the time of each call. Once one changes, the same text asks again.
Files outside the folder are not read for this. A file the command only reaches indirectly (a module a script
imports) is still not covered.
