# Enzo: instructions for Claude Code

Read this first in every session. It carries the context from earlier sessions.

## Source of truth

- `docs/spec/ENZO_SPEC.md` is the bible. Follow it literally. Never edit it (it must stay byte-identical).
- Architecture decisions live in `docs/adr/`. Record each new decision as an ADR.
- Before building a feature, re-read its spec section, including its "How to verify" steps.

## How Atishay wants to work

- **Communication:** short bullet points, plain language, lead with the answer. No walls of text. Never hide problems.
- **Verify, never assume:** check current versions and APIs against registries or the installed source, not memory.
  Test live, not just unit tests. When fixing a bug, show the regression test failing without the fix.
- **Modern and optimal:** before implementing, double-check it is how a strong engineer would build it today.
- **Blockers:** find a reasonable way around small ones. On a hard blocker, stop and ask. Fail loudly.
- **Coding discipline (Atishay, 2026-12-02):** load the `karpathy-guidelines` skill (`.claude/skills/karpathy-guidelines`)
  before writing or changing code, and follow it: surface assumptions, simplest code that works, surgical changes only,
  verifiable success criteria. Build agents follow it too.

## Decisions from Atishay (2026-11-17)

- Memory rides inside the new user message, after the history (ADR 0007): cheaper, cache-friendly.
- Terminal app moves from Ink to OpenTUI (what OpenCode uses); pin the version, users need Bun.
- Bring your own account: Enzo ships no models. Users connect their own provider accounts (`/login`,
  `/models`, `/model`). ChatGPT via Sign in with ChatGPT (plan pays); Claude only via the user's own API
  key (Anthropic forbids app logins); Grok API key first, subscription login experimental; Kimi API key.
- Model catalog grouped fast / balanced / powerful with recommendations; defaults balanced (Claude
  Sonnet 5.5, GPT-6.2 Sol); smart routing per task, spread across the providers the user connected.

## Decisions from Atishay (2026-11-18)

- Enzo is **local-first and single-user**, like Claude Code / OpenCode but a personal agent: each person
  installs their own private copy, connects their own model accounts, grants permissions (files, browser,
  apps), and their data stays on their machine. No Enzo-run servers, no user accounts, no tenant separation.
- **One-line install, then `enzo`** (issue #23): everything bundled, nothing to pre-install (Postgres
  bundled, terminal app compiled, web app served by the gateway); `enzo web`, `enzo doctor`, `enzo update`.
- **24/7 later, still single-user:** `enzo deploy` runs the same private Enzo on an always-on machine the
  user owns (their cloud VM or a home machine). Until then, background work runs while the computer is
  awake; missed jobs run on wake and say they are late. A hosted service for everyone is not planned.
- Core tools hand-built; services via MCP. Order: GitHub connector (MCP), one-line install, then
  memory/background; **laptop use** (computer control with per-action approval) and a web agent after the core.

## Decisions from Atishay (2026-11-20)

- **Laptop use: approve once per task**, not every step. Enzo shows the task (what, which apps) once,
  then clicks and types on its own. It still pauses, with the exact action, before anything
  irreversible (send, buy, delete, post, enter a password or card; spec §12.3). A visible "Enzo is
  using your computer" sign and one key that stops it. macOS Screen Recording + Accessibility are
  granted once in System Settings; `enzo doctor` checks them.
- **Browser use is part of laptop use:** a real browser driven directly (its own profile; the
  user's logged-in one only with permission), for research, price comparison and checkout (the
  purchase waits for approval). Screen control is for desktop apps.
- Order after memory: reminders/scheduling + goals → Gmail/Calendar (MCP) → compaction (§5) →
  laptop + browser use → `enzo deploy`.

## Decisions from Atishay (2026-11-30)

- **Personal agent first;** the coding agent stays minimal (files, `run_command`, GitHub).
- **Documents beyond text:** Enzo reads PDFs and Word files and makes and edits Word (.docx) and PDF documents.
- ~~Messaging surface: Telegram~~: removed 2026-12-05 (see below).
- **Images and video** are made with the user's own connected accounts (bring your own account): cost shown first,
  a daily limit, provenance kept.

## Decisions from Atishay (2026-12-03)

- **First run is a guided setup, then the chat** (`enzo setup` re-runs it): a model account first (Sign in with ChatGPT or
  a key), then optional steps, each with "skip" and "why": Tavily, Google (users bring their own OAuth client: step-by-step
  help with links and what to click), GitHub, Mac permissions. Each step checks it worked (✓) before moving on;
  a 30-second tour of what to try at the end.
- **Phone access:** Tailscale (free personal plan), later, once the gateway has a token.
- **Search by meaning:** keep the proven open model, hosted in Enzo's own GitHub release (no training our own).
- **Approvals: three choices on every card:** Approve once · Approve for this session (the same kind of action, e.g.
  `pytest` in this project) · Decline. Risky actions (sending, payments, deleting, `rm`, `git push`, merges) always ask,
  even after "approve for session".
- **Playbooks are the user's own from day 1:** Enzo learns from repeated asks and routines and suggests playbooks ("you
  do this every Sunday: save it?") and edits to existing ones; nothing is saved or changed without an approval card.
  Users view and edit them (`/playbooks`, plain files) in `~/.config/enzo/skills`, out of reach of Enzo's file tools and
  web pages. Every install starts clean and personalises to its own user.
- Send the pixeltable-pgserver upstream report (`-march=native` pgvector).

## Decisions from Atishay (2026-12-04)

- **Voice notes:** speech becomes text with the user's own OpenAI account (an API key; a ChatGPT sign-in does not cover
  it), web app first; no speaking back yet (OpenAI's speech models shut down 2027-01-06).

## Decisions from Atishay (2026-12-05)

- **Telegram is removed entirely** (ADR 0057): no messaging surface for now. A bot token saved before is deleted at start.
- **Gateway Origin check: yes.** State-changing requests from another website are refused.
- **Muse tabs:** build an Ideas view and one pinned main chat (Claude decides what Ideas holds).

## Decisions from Atishay (2026-12-18)

- **A hosted demo for recruiters, and the one-line install** ("Both"): a few visitors, mainly recruiters and
  hiring managers, must be able to try Enzo with one link or one command. The demo is one whole private Enzo per
  invite behind one front door, on a machine Atishay runs, with his key and a provider spending limit (ADR 0103,
  `docs/ops/demo.md`). Amends 2026-11-18 for this demo only: Enzo stays single-user.

## Git and GitHub

- Branch from `main`: `feat/…`, `fix/…`, `chore/…`, `docs/…`.
- Commits: one line, Conventional Commits, e.g. `feat(brain): add provider fallback with single retry`.
- Commit identity: Atishay Jain (`Atishay8192261`), or Enzo using its own authenticated GitHub identity for work it performed. Disable automatic Claude attribution and omit Claude, Codex, and other AI co-author trailers.
- Cloud and laptop agents claim work and post verification evidence in [the shared handoff](https://github.com/Atishay8192261/Enzo/issues/129).
- Every change lands through a PR that fills `.github/pull_request_template.md`. CI must be green.
- Merge method: rebase-merge. Delete the branch after merge.
- Standing permission from Atishay: merge your own PRs once CI is green.
- **Cadence (Atishay, 2026-11-18): slow down.** One PR per complete, user-visible feature, opened only
  when it is built, tested (unit, mutation, live) and documented. A few meaningful commits per PR (e.g.
  the bug fix, then the feature), each one building on its own. No docs-only, micro or follow-up PRs:
  docs and small fixes ride with the feature they belong to.
- Cloud sessions: GitHub GraphQL is blocked, so use `gh api` REST endpoints. They cannot create repos,
  delete branches, or approve PRs (GitHub never allows approving your own PR). The repo may be checked
  out as `Enzo` or `enzo`.

## Stack (ADR 0001)

- `server/`: Python 3.13, FastAPI, Pydantic v2, uv. ruff, mypy `--strict`, pytest with warnings as errors.
- `clients/sdk`: the only TS code that talks to the gateway. `clients/web`: React + Vite.
  `clients/cli`: OpenTUI 0.9.2 (pinned, pre-1.0) on Bun 1.4.4 (ADR 0008). `clients/chat`: shared chat state.
- Biome (lint/format, Markdown excluded), TypeScript 7, Vitest. pnpm workspace.
- Package `enzo-agent` on PyPI (`import enzo`, command `enzo`); migrations live in `server/src/enzo/migrations`.
- Postgres 16 + pgvector for persistence (ADR 0005); installed copies bundle it (`pixeltable-pgserver`, ADR 0016). No agent frameworks: brain adapters, loop, memory and
  safety are hand-built on official provider SDKs.

## Commands

```bash
cd server && uv sync && uv run ruff format --check . && uv run ruff check . && uv run mypy src tests && uv run pytest
```

```bash
pnpm install && pnpm check && pnpm typecheck && pnpm test && pnpm --filter @enzo/web build
```

`server/tests/app` opens the built web app in a real browser on a real gateway, with a scripted model. It
skips until `pnpm --filter @enzo/web build && cp -r clients/web/dist server/src/enzo/webapp`; CI always runs it.

One command runs everything from a clone (checks tools, installs, creates the DB, migrates, starts the
gateway, opens the app): `scripts/dev.sh` (`web`, `doctor`, `setup`; also `pnpm dev`). Keep it working.

Postgres 16 with pgvector is required (tests use a real database, never mocks); pgvector serves search by
meaning (ADR 0030). Local dev URL:
`postgresql+asyncpg://enzo:enzo@localhost:5432/enzo` (`ENZO_DATABASE_URL` overrides). Set it up with:

```bash
sudo apt-get install -y postgresql-16 postgresql-16-pgvector && sudo pg_ctlcluster 16 main start
```

```bash
sudo -u postgres psql -c "CREATE ROLE enzo LOGIN SUPERUSER PASSWORD 'enzo'" && sudo -u postgres createdb -O enzo enzo
```

If a resumed session finds Postgres down: `pg_ctlcluster 16 main start`. Migrations: `uv run alembic upgrade head`.

Run pieces by hand: `cd server && uv run enzo-server` (port 8787; it requires its token, ADR 0097), then
`ENZO_API_TOKEN="$(cd server && uv run enzo token)" pnpm --filter @enzo/cli start`; for the web app use
`scripts/dev.sh web` (it prints a one-time sign-in link). The Bun version lives in `.bun-version` (CI and the script read it).

## Gotchas already found

- Browsers throw "Illegal invocation" when `fetch` is called as a method of another object; the SDK wraps it.
- `EventSource` cannot POST: the SDK parses SSE from `fetch` (tested at every byte split).
- OpenTUI tests (`bun test`): render, type, wait and tear down inside React `act()` (helpers in
  `clients/cli/src/App.test.tsx`). Its `waitForFrame` does not let async work run: wait with real time.
- Real-terminal check (reads the screen through a terminal emulator), with a gateway running, in clients/cli:
  `ENZO_API_TOKEN="$(cd ../../server && uv run enzo token)" uv run --no-project --with pyte==0.8.2 python -I scripts/tty-smoke.py . "$(mktemp -d)"`.
- React StrictMode runs effects twice in dev: one-time startup work must be shared (see `connect()` in
  `clients/web/src/useChat.ts`), or it runs twice.
- Starlette's `TestClient` needs `httpx2`, not `httpx`.
- Biome formats Markdown by default; it is excluded so the spec stays verbatim.
- FastAPI has native SSE (`fastapi.sse`); no extra streaming library needed.
- Pydantic `model_validate_json(..., strict=True)` with `extra="forbid"` rejects coerced types and unknown
  fields: use it to validate tool-call arguments from the brain.
- Never name a module after a stdlib module (e.g. `types.py`): scripts run from that folder break.
- Every price in `brains.toml` carries its source and read date; an unconfirmed price is left out (cost unknown).
- Providers bill cache writes per retention (OpenAI 30m/12h, Anthropic 5m/1h): keep `cache_write_breakdown`.
- Tests: shared helpers live in normal modules (`tests/brain/schemas.py`), never imported from `conftest.py`.
- Prove a test has teeth: break the code on purpose, watch it fail, restore. Mind test order: a
  mutation can survive only because tests ran in a lucky order.
- Alembic `fileConfig` disables existing loggers unless `disable_existing_loggers=False` (kept in env.py).
- Mutations that make code hang need timeouts: pytest has `timeout = 30`; run mutation loops under `timeout`.
- Provider SDKs retry on their own (Anthropic: 2 retries). Adapters must set `max_retries=0` (ADR 0002).
- Current Claude models (Opus 5.5, Sonnet 5.5) reject forced `tool_choice` with a 400.
- Claude thinking blocks must be replayed unchanged: `model_dump(mode="json", exclude_unset=True)`.
- Cloud sessions: `api.anthropic.com` bypasses the egress proxy, so a key saved as a network secret is
  not injected there. Live Claude tests need another route.
- OpenAI: never use `responses.stream()` / `get_final_response()` in adapters: parsed wrappers add fields
  that break replay, and an "incomplete" (max tokens) stop raises. Read raw events (ADR 0002 #9).
- `curl` reaches `developers.openai.com`, `WebFetch` does not (different network path): fetch docs with
  `curl` (`/llms.txt` lists Markdown pages).
- FastAPI's 422 errors echo the submitted value (`input`): the gateway's handler drops it, so a bad
  request never sends a key back.
- Anthropic SDK 2.9 sends API keys as `Authorization: Bearer`, not `x-api-key` (check the installed source).
- Cloud sessions: the proxy blocks api.x.ai, api.moonshot.ai and api.openai.com (403). Key checks there
  report "could not check", which is correct; live tests need those hosts allowed.
- OpenTUI 0.9.2 has no password input: `clients/cli/src/KeyPrompt.tsx` reads keys via `useKeyboard` +
  `usePaste` into a ref and draws dots. Tests paste with `mockInput.pasteBracketedText`.
- GitGuardian flags realistic fake keys: tests use `tests/fakes.py` `fake_key()` (low entropy). Force-push
  is blocked here: to drop a flagged commit, push a new branch, open a new PR, close the old one.
- Auto may change the model inside a turn, within one provider: when the job shows or its steps keep failing (ADR 0133,
  `enzo.agent.auto`). A model the user picked never changes. Native reasoning parts are keyed by provider, not model:
  Claude drops another model's, OpenAI's answer is unverified, so a refusal goes back to the model before. The `done` event's `model` is the served model.
- `pnpm -s typecheck` hides failing packages' errors: run plain `pnpm typecheck` and read the output.
- Live streaming replies without real keys: a mock OpenAI-compatible server that streams
  `response.output_text.delta` then `response.completed` drives `OpenAIBrain` end to end.
- Provider keys come only from connected accounts. Environment keys are opt-in (`ENZO_USE_ENV_KEYS=1`) and
  then shown as method `environment` (#24): `build_brain`/`has_key` never read `os.environ` on their own.
- `done` events carry `failure` (e.g. `not_connected`) so each client words failures for its surface (#25).
- Tools that return outside content set `untrusted_output=True` (fenced by the registry); gated tools give a
  plain `summary` for the approval card. Never show tool names to users (§10.3).
- Tavily keyless search runs out fast under testing: tests mock it; connect a free key for real use.
- trafilatura warns about urllib3 SOCKS on import: `enzo.tools.web` silences exactly that warning.
- MCP tools: `enzo.connectors.mcp`. Approval unless the server marks `readOnlyHint`; outputs fenced; rate limit
  stops the connector 15 min, a rejected token until reconnect. Test servers: in-process `MCPServer`, and
  raise `mcp.server.mcpserver.exceptions.ToolError` (other exceptions reach clients as a generic message).
- GitHub MCP (checked live 2026-11-18): all 25 allowlisted tools exist; reads carry `readOnlyHint`;
  `pull_request_read` `get` returns REST-shaped JSON (`head.sha`), `get_diff` returns `{"diff": "..."}`.
- GitHub MCP is hosted (`api.githubcopilot.com/mcp/`, blocked in cloud sessions unless allowed). The cloud
  proxy only allows repo-scoped `api.github.com` paths (`/user`, `/versions` are refused here).
- Secrets: `enzo.accounts` vault (keychain or AES-GCM file with `ENZO_VAULT_KEY` or `vault.key`; with no keychain and nothing saved, the gateway makes `vault.key` itself, with a warning), never plaintext (ADR 0009).
- Sign in with ChatGPT (OpenAI SIWC "ChatGPT plan usage", read 2026-11-18): public `api.openai.com/v1`
  Responses with the OAuth token, never `chatgpt.com/backend-api`. First sign-in `client_id=dynamic_agent_client`,
  then the issued id; `ext_agent_host_id` per install. Plan route: `store:false`, `stream:true`, no
  `max_output_tokens`, tools in a namespace. The callback is the gateway (`127.0.0.1:<port>/auth/callback`).
  Tests: `tests/accounts/fake_openai_auth.py` (real RSA-signed ID tokens; its transport yields, so races are real).
- OpenTUI wraps long lines mid-word: put a link a user must click or copy on its own line.
- Vite's dev server can keep serving an old `@enzo/chat` after edits: restart it with `--force` before
  judging a live web check.
- Brain HTTP uses `enzo.brain.transport` (TCP keepalive, 300 s read, 15 s connect; ADR 0015). The SDK
  defaults (600 s read) once locked a chat for 10 minutes (#46). Tests that fake a provider over HTTP
  monkeypatch `enzo.brain.factory.brain_http_client`.
- `asyncio.timeout` turns the cancellation into `TimeoutError` only when its block exits: catch it
  outside the `async with` (see `_stoppable` in `agent/loop.py`).
- Every tool call must be answered in the next message, or providers refuse the whole history (#39):
  `enzo.agent.history` closes calls the user moved on from and repairs older chats.
- An approval id covers the call id too (ADR 0014): a decision never applies to a later request.
- OpenTUI drops keys typed while the input is unfocused (an approval card or a dialog is up). The input
  stays focused while a reply streams; Enter then keeps the text instead of sending it.
- OpenTUI tests: the test renderer ignores flex `gap` (a real terminal draws it), so test content and order;
  check spacing live in a pty. `pressKey("up")` types the letters: use `pressArrow`, `"ESCAPE"`, `"RETURN"`,
  `"TAB"`. Shift+Enter needs `kittyKeyboard: true` (legacy terminals send a bare `\r`; OpenTUI asks real
  terminals for the kitty protocol by default). `testRender` quits on Ctrl+C unless `exitOnCtrlC: false`.
- Logs (`enzo.logs`, ADR 0019): JSON lines with the chat and `turn` from context variables; never
  message text. uvicorn needs `log_config=None` or it swaps our handlers out; its `color_message` holds
  escape codes. Our loggers get `propagate=False`: a test that configures logging must undo it.
- OpenTUI wraps at `-`, `/` and even no-break spaces: a long URL gets its own line (markdown
  `inlineHook`, `clients/cli/src/links.ts`), and a step's status and time are their own text.
- Keys can arrive faster than React redraws (fast typing, a macro): key handlers read the input's
  live `plainText`, never the last rendered state. Test it: type, then more keys + Enter in one `act()`.
- Memory (`enzo.memory`, ADR 0020): full-text search only (the bundled Postgres has pgvector but no
  `pg_trgm`). Tools read the chat and run from `enzo.context`. `mkstemp` files are already 0600.
- SQLAlchemy 2.1 deprecates `Result.tuples()` (warnings are errors here): iterate rows directly.
- Reminders (`enzo.schedule`, ADR 0021): the runner checks the wall clock every ≤30 s (timers stall while a
  Mac sleeps). httpx2's ASGI transport does not stream: test `/events` with a real uvicorn server.
  A gateway stops answering before its exit hooks finish: wait for the process, not for health.
- Scheduled tasks (ADR 0022): a run is `service.send(..., origin="schedule")` in the task's own chat; its
  framing rides in `TurnMeta.note` (context part), so clients show only the instruction. `job_var` tells
  `finish_task` which task is running. A task is claimed only while `running_since` is null.
- Bun's default 5 s test timeout kills a slow test but leaves it running, which breaks the tests after it:
  the `test` script passes
  `--timeout 20000` (Bun 1.4 ignores a `timeout` in `bunfig.toml`). Shared terminal test helpers live in `clients/cli/src/testing.tsx`.
- React reuses a component at the same spot: dialogs get `key={kind}`, or a typed filter carries over.
- Tree-sitter code highlighting fails inside `bun test` (it warns and falls back) but works from source and
  in compiled binaries.
- Step words come from `Tool.activity` (then the approval `summary`, then a generic line), made printable
  and short by the registry: arguments come from the brain, so escape codes must never reach a terminal.
- Per-turn usage groups brain calls by save: a turn's messages share one transaction `now()`, and each
  call belongs to the first save after it started (`enzo.gateway.usage.per_turn`).
- A command card's title echoes arguments only when the command takes them (`echoOf`): a key pasted after
  `/login xai` must never be drawn.
- Tests share one database per session: list endpoints must be checked against the test's own ids.
- A fresh terminal chat has no id until its first message (`useChat` `start: "fresh"`): code that waits for
  "connected" must use the status, not `conversationId`.
- Uvicorn re-raises SIGTERM after shutting down: without a handler that exits normally, atexit hooks (the
  bundled Postgres stop) never run (`enzo serve`). The launcher also catches SIGHUP/SIGTERM to release.
- A child process that exited stays a zombie until reaped and still "exists" to `os.kill(pid, 0)`: use
  psutil's status and `wait()` your own children (`enzo.launcher`).
- uv_build puts files in the wheel even when git ignores them (`webapp/`, `_release.json` at release).
- Background jobs from a non-interactive shell ignore SIGINT: test Ctrl+C in a pty, not with `&` + `pkill -INT`.
- Running as root, pgserver runs Postgres as a `pgserver` system user: root-only failures there are not
  user bugs. Creating test users is blocked in this sandbox; CI runners (non-root, Linux + macOS) cover it.
- Google MCP (`gmailmcp`/`calendarmcp.googleapis.com/mcp/v1`, checked 2026-11-25) answers `server/discover` with
  "Invalid params": use `Client(mode="legacy")`. Its 401/429 bodies are JSON-RPC results, which the SDK turns into
  "Server returned an error response", so `enzo.connectors.mcp` reads the HTTP status through an event hook.
- Google MCP confirmations (ADR 0026 #10, docs 2026-12-11): servers ask with MCP 2026-07-28 form elicitation
  (`input_required` + `requestState`); a client without the capability gets -32021. `Client(mode="2026-07-28")` works
  (the SDK needs `ttlMs` in tools/list). `McpServer.confirms` turns a question into a `not_run` step, then a card.
  Only a step whose card the user approved answers it (`enzo.context.approved_var`, set by `registry.execute`; None =
  background work such as `Sources.call`, which hears the plain reason). Custom connectors can't be named gmail/calendar/drive.
  The OAuth client needs "Use this client for an AI-powered agent" ticked.
- Google Drive (ADR 0026 #11): `drive.readonly` + `drive.file` (never `drive`); reads + `create_file` only. Real Drive tools
  carry `outputSchema` and the SDK validates `structuredContent` against it: fake results must fit (`tests/connectors/fake_google.py`).
- Google accepts any loopback port and path for a Desktop OAuth client. Tests fake Google over HTTP with its real
  tool schemas (`tests/connectors/fake_google.py`, `google_tools.json`).
- Evals: each task runs in a fresh `contextvars.Context()` (`service.send` sets the chat var in the caller). Changing
  a task means bumping `VERSION` and `FINGERPRINT` (the failing test prints it); the scripted agent is
  `enzo.evals.scripted`. The router is pinned per run (`evals.harness.pinned`): no fallback.
- `enzo eval` and the gateway share the vault: ChatGPT renewal holds `.chatgpt-renewal.lock` and re-reads inside it.
- Time to first token: `CallRecord.first_token_ms`, logged as `ttft_ms`, not in the ledger. `enzo.redact` scrubs keys.
  JSON escapes C0 control characters but not C1 (`\x9b`): strip both before printing (`tracing.printable`).
- Memory.md carries an "Enzo wrote this copy at …" comment: a missing line counts as removed only if its memory existed
  by then; without the comment nothing is removed. File tools refuse Memory.md and Goals.md by casefold name or samefile.
- Goal rules live in `enzo.goals.store`, not only in the prompt; `user_today(now)` (in `enzo.today`) uses the turn's zone. The OpenAI
  adapter sends tool errors as `Error: {json}`: a mock provider must strip that prefix.
- `enzo.today.not_yet` refuses a `happened_on` after the user's today (memory, person facts, goal and tracked
  evidence; ADR 0020 #10). The memory tools cannot import `enzo.goals.store` (it imports the memory guard).
- Compaction: the prompt is `build_view(transcript, latest compaction)`; never edit stored messages. Kept turns from
  before a summary lose their replay data (Claude's thinking prefix check). Tools + system prompt are ~6.6K tokens: a
  small `compact_at` in a test config must sit above that. Helpers: `tests/compaction/fakes.py` (`RuleBrain`, tiny
  windows; give services a short `system_prompt`). Stored texts: `data_dir()/context/<chat>/`, ids are content hashes.
- Browser (`enzo.browser`, ADR 0027): Playwright 1.65 `page.aria_snapshot(mode="ai")` refs (`[ref=e5]`) stay with
  their element across snapshots (`page.locator("aria-ref=e5")`); a default-mode snapshot resets them. A missing ref
  waits the full timeout: pass a short one. Playwright turns Chrome's sandbox off by default: Enzo keeps it on unless
  root. Routes see only a redirect's first request; a blocked navigation leaves `chrome-error://` (Enzo goes back).
- Tools that ask only sometimes: `prepare` returns `Prepared(..., ask=True, summary=...)`; `ToolStoppedError` → step
  "stopped". `service.stop` is async; `ConversationService` hooks (`turn_ended`, `moved_on`, `stop`) end what a turn
  left running. Browser tests use a real Chrome/Edge/Chromium (or `ENZO_BROWSER_PATH`) and `tests/browser/shop.py`;
  with `CI` set and no browser they fail, never skip.
- At most once (ADR 0116, migration 0044): a call is on record (`started_calls`) before it runs; cut off, it is `unknown` and
  never repeated by Enzo unless its tool is marked `reads=True`. A new tool that only looks something up gets that mark, one
  that changes anything does not. `enzo.agent.unfinished.settle` closes a cut turn; `service.recover()` runs first at a start.
  A test that leaves a rig working ends with `idle()`; closing waits for turns to be written down (`service.close`).
- The saved line (ADR 0117, migration 0048, `enzo.store.turns`): every message and job is a row in `turns` before anything is
  done with it; `turns.id` is the turn id everywhere. `service.send` never refuses a second message, it waits. The answer to
  the last open card starts its turn on the server. At a start `recover()` settles, then `go_on()` runs what waited, last.
  The user's message joins a running turn after its step (`enzo.steer`): a turn starts at `turn_starts`, not at each user message.
  Apps: `LiveChat` (`clients/chat/src/live.ts`) keeps a window in step (one stream on screen, `chat` events, messages kept until
  the 200); tests play Enzo with `FakeLine` (`@enzo/chat/testing`).
- Tools that send text to third parties declare `outbound` (Outgoing: message/field/search/address); MCP servers use `McpServer.outbound` and `Ready(sends=…)` for text outside the arguments; the loop checks them in `_gate`. Privacy tests share one database: the `rules` fixture in `tests/privacy/conftest.py` clears rules; avoid names other tests remember.
- Tests set `ENZO_EMBEDDINGS=off` (conftest) so no gateway downloads the model; real-model tests need `ENZO_TEST_MODEL_DIR`. pgvector here is 0.6.0, bundled 0.8.7: use only the `vector` type and exact `<=>`. onnxruntime has no type information (mypy override). Dev Postgres needs `postgresql-16-pgvector`.
- `ConceptEmbedder` splits words at digits and hashes unknown ones onto 64 spare dimensions: a random test word
  (`zq<hex>`) shares one with a short chat about 1 run in 15. A test that a chat is not found by meaning draws a word
  with no overlap (`tests/test_chat_search.py`), and checks only its own chats.
- pixeltable-pgserver builds pgvector with `-march=native` (SIGILL without AVX-512): the release builds a portable one
  (`build_pgvector.sh`, manylinux_2_28) and `enzo.bundled_vector` swaps it in before each start; without it the server is
  `enzo.pgvector=off` (no vectors, words only). pgserver is pinned `==`. Check: `.github/release/check_pgvector.py --cpu EPYC` (non-root).
- `ConversationService.planner` (TurnPlanner: plan / step_saved / turn_done) shapes turns; turn_done runs after the chat is released; `background=True` turns make a user's message wait instead of 409. Test helpers: `tests/subagents/fakes.py` (RoutedBrain routes by the chat's first message; `hold(route, n)`); close rigs before truncate.
- A gated tool's `prepare` runs again on resume: a pin that changes on every run (a timestamp) asks again forever; pin to the content. Never pass `extra={"event": …}` to a log call (it replaces the event name). Watches are a `Runner` worker (`runner.add`); in tests call `runner.tick()` then `watcher.settle()`.
- Images (ADR 0033): `ImagePart` holds an id only; `Router.attach` fills `data`/`detail` per call and keeps them out of every dump. `POST /images` takes raw bytes (name and source in `x-enzo-image-*` headers); `CantSeeImagesError` is a 422 before anything is saved. Test images: `tests/images/pictures.py`; test the clipboard live with Xvfb + xclip. Anthropic's vision table and its reference code disagree at 2000x1500: follow the code.
- Deploy (`enzo.deploy`, ADR 0034): ssh in BatchMode with `sh -s` scripts; the tunnel is `ssh -N -L 127.0.0.1:P:127.0.0.1:P` (same port both ends, for sign-in callbacks); a remote vault reads `config/vault.key` (0600) after `ENZO_VAULT_KEY`. Tests: `tests/deploy/fakes.py` (fake systemctl/loginctl/launchctl, `FAKE_RUN=1`, fake ssh with a port relay); one-machine live runs need `ENZO_TUNNEL_PORT`.
- Migrations are chained in the order they landed: 0011 is unused; 0012 privacy, 0013 chunks, 0014 helpers, 0015 hooks,
  0016 workflows, 0017 people, 0018 library, 0019 media, 0020 telegram (dropped by 0027), 0021 projects, 0022 library search, 0023 session approvals, 0024 plan estimate, 0025 voice notes, 0026 daily brief, 0027 telegram removed, 0028 ideas + main chat, 0029 fork affinity, 0030 memory import, 0031 temporary chats, 0032 chat words without labels, 0033 workflow notice step, 0039 panels, 0040 workflow inputs outside, 0041 tool call labels. A branch renumbers on landing (and fixes its ADR). The messages `origin` check holds user, schedule, brief, handoff and watch.
- Changing a built-in workflow means bumping its `version` and its pinned fingerprint (`tests/workflows/test_definition.py`).
  A workflow step is a helper with `step_id`: its news goes to `Workflows` through `Subagents.listen`, never as helper
  notices. Test helpers: `tests/workflows/fakes.py` (`flows()`, `Flows.ended` waits until the end is reported).
- People (`enzo.people`, ADR 0036): one relation, one birthday and one tie per pair at a time (partial unique indexes);
  links to goals and jobs live in `enzo.store.links` (no import cycle); a `yearly` repeat exists.
- Never put `created` (or any other LogRecord attribute) in a log call's `extra`: it raises once info logging is on.
- Sign-out returns facts (`method`, `label`, `remote_sign_out`, `remote_failure`); each app words them. `enzo.accounts.revoke`
  retries a network failure or 5xx within 20 s; sign-out holds the renewal locks.
- Web replies: `clients/web/src/Markdown.tsx` (react-markdown, no raw HTML, `safeUrl`, images become links).
- Desktop apps (`enzo.desktop`): macOS PyObjC (`screencapture`, AX, Quartz events, event-tap Esc), Linux X11 python-xlib +
  AT-SPI over jeepney. Tests: `tests/desktop` (FakeDesktop; real Xvfb + GTK `postbox.py` via `xdesk.py`, needs xvfb,
  xdotool, at-spi2-core, python3-gi, gir1.2-gtk-3.0); `ENZO_DESKTOP=0` turns it off.
- `gateway/app.py` `_running` sits at ruff's 50-statement limit: build new parts in helpers (`_records`, `_workflows`).
- `scripts/dev.sh` is tested by `server/tests/test_dev_script.py`: fake `psql`, `uname`, `node` … on PATH set
  each state (Mac/Linux, role or database missing, old server). Keep its FIX lines covered there.
- Pin actions by commit: `git ls-remote https://github.com/<owner>/<repo> refs/tags/<tag>^{}` (the API only
  reaches this repo from cloud sessions).
- Verify (`enzo.verify`, ADR 0037): checks reuse the eval harness (`task_service`/`converse`/`run_task`), each task in a
  fresh `contextvars.Context`. The scripted agent lives in `enzo.evals.scripted`. `MCPServer` configures root logging:
  pass `log_level="WARNING"`. Test teeth live in `tests/verify`. Other runs make `enzo_eval_*` databases at any time:
  a test checks only its own (record what `harness.throwaway_database` yields).
- Files a turn makes go with its reply (ADR 0038): `Tool.delivers`; `enzo.agent.delivery` reads them from the transcript;
  `done.files` is empty while waiting for approval; `GET /files/{path}` serves only the Enzo folder, as an attachment.
- Boxes (`enzo.boxes`, ADR 0118): every command runs boxed (Landlock + seccomp by ctypes, Seatbelt), one folder per box under
  `<state>/boxes`. `reach.py` says what a command may touch (hidden files are closed by themselves: a new tool folder goes in
  `TOOLS`); `kept.py` undoes changes to Memory.md and git hooks. People read "sandbox", never "box". `github.py`: eight exact `gh` commands get `gh`'s sign-in, in a box with nothing of the user's in it; never widen it by letting the user's text, a file or a repository in. `needs.py`: what a command plainly needs, said on its first card. Two traps: in Seatbelt a rule for `file-read-data` beats a later one for `file-read*`, and `getcwd` needs the folders above readable (literal).
  A program Enzo starts by itself goes through `enzo.programs` (`run`, `start`, `popen`, `find`), never `subprocess` or `shutil.which`: a command may have left one of that name in its folder.
  Landlock only opens, never closes inside what it opened. ctypes needs `argtypes` for variadic calls on Apple Silicon.
  Tests that must reach something real pass `Space(..., outside_sandbox=True)`.
- The line for commands (`boxes/line.py`, ADR 0118): `Tool.line` waits for a place before the tool's time limit starts; the step's
  own words change with a `tool_label` event (`StepSays`). `boxes/limits.py` stops a command that takes too much memory or disk.
  On macOS never call psutil's `memory_full_info` on another program: the call can hang for good. Use `proc_pid_rusage`.
  A tool that runs the user's commands needs `line=boxes.line.place`. One command of a turn runs at a time: a test that needs two sets `turn_var`.
- `run_command` (ADR 0039): every command asks with its exact text; its environment is an allowlist (never `ENZO_*` or
  keys); under a keeper (`enzo.boxes.keeper`, stdlib only) that stops all it started at the end, on timeout or stop, and when
  Enzo dies (its lifeline pipe closes). Its result starts with `made` (files new or changed
  in the Enzo folder that the command names, 1–10, kept whole when shortened); `Tool.reports_made` makes `Delivery` attach them (ADR 0038 #8).
- Skills (ADR 0039): `enzo/skills/playbooks/*.md` (title/when header, `---`, Steps / Check before saying it is done /
  Present); a playbook without its check section fails to load.
- Alembic options are configparser values: a URL holding `%` (the bundled server's `host=%2F…` once SQLAlchemy renders
  it) must be set as `%%` (`enzo.store.migrate.upgrade`, `migrations/env.py`).
- Tool focus (ADR 0040, `enzo.tools.focus`): a core set is offered every call; other tools have `Tool.toolbox` (set with
  `in_toolbox`, connectors = group) and load via `load_tools`. Loaded = `load_tools` results in the messages sent (sticky,
  load order; dropped by compaction). Gates and runs use exactly what that reply was offered (`ToolRegistry.offering`,
  `not_offered`); `only()` clears toolboxes. A new tool lands in a toolbox unless the wiring test's core list says otherwise.
  Test brains that call toolbox tools must load first (SuiteAgent does it from the catalog). Eval suite v3: `TOOLBOXES` is
  part of the fingerprint.
- `note_person` with a known name adds to that person unless relation (by kin group) or birthday disagrees (`_known_as`).
  People recall: user messages fully, `brief` names only, none for schedule/watch/handoff/workflow steps; the People.md
  edit note only for the user's own messages.
- A mock provider must give each tool call a unique `call_id`: a reused id counts as already decided and is declined
  without asking.
- `enzo.documents`: `tools.py` reads PDF/Word and makes CSV sheets and web pages (ADR 0042); `office.py` makes and edits
  Word/PDF from blocks (ADR 0044: python-docx / fpdf2, DejaVu fonts in `documents/fonts`). One "documents" toolbox (8 tools),
  registered in `gateway/app.py` `_surfaces`. Edits by block number from `.enzo/documents/<path>.json` (content + sha256).
  Tests open files with python-docx and pypdf (a runtime dependency). markdown-it already rejects `javascript:`: test the
  scheme filter with `ftp:` or relative links. Test PDFs to read are hand-built in `tests/documents/samples.py`.
- Library (`enzo.library`): rows over files in the Enzo folder; `KeepDelivered` turn hook, `POST /library` / `keep_in_library`;
  a missing file is hidden, not deleted; remove → `.enzo/trash` + `removed_at` (partial unique index on path). Tests share
  one DB: unique paths. `read_document` asks via `prepare` only outside the Enzo folder, and there reads only document
  types. `POST /documents` saves into `Documents/`; apps add "Attached: <path>".
- Cards: `show_card` is read back from its own result (`keep_whole`) by `enzo.agent.delivery.cards_of_turn` /
  `cards_per_message`; `done.cards`, stored message `cards`. Citations: `SearchHit.cite` / `Page.cite` = `[site/path](url)`;
  `@enzo/chat` `placeCitations` / `isCitation` move punctuation before citations, never inside code.
- `origin_var` (`enzo.context`): who started the turn (set in `send`; `resume` reads the stored origin); chat tools
  (`list_chats`, `read_chat`) run only when it is "user".
- CLI test fake (`testing.tsx`) needs `file`, library and media methods; Library save tests use
  `screen(..., { downloads })`.
- Media (`enzo.media`, ADR 0045): makers are `[media.models.*]` in brains.toml. `prepare` pins `maker` only when it asks;
  the handler refuses a call without a pinned maker. xAI reports exact cost in `usage.cost_in_usd_ticks` (1e10 per
  dollar). Tests: `tests/media/fakes.py` (`FakeProviders`); media tests clear the media tables themselves.
- `npx biome check --write .` rewrites biome.json's `docs/verification/**` glob: run it on `clients` only.
- Biome's linter can stop with "terminated abnormally (possibly out of memory)" in cloud sessions and then reports nothing: run `NODE_OPTIONS=--max-old-space-size=4096 pnpm check` (CI caught a lint error it hid). If it still stops, run
  `node_modules/.bin/biome check .` directly (that worked when `npx` did not). Biome formats JSON files too (test data included).
- Code projects (`enzo.coding`, ADR 0041, migration 0021): folders granted once (`/projects add`, or a `grant_project` card
  naming the real path); never home or anything holding it, `~/Library`, hidden, system or Enzo's own folders (casefold).
  `inside()` refuses `..`, `~`, links out and `.git` in any case. "code" toolbox (14 tools): every change asks with its diff,
  pinned to the file's content; commands use `run_command`'s runner; git runs with `core.fsmonitor=false`,
  `--no-ext-diff --no-textconv`; commit only the named files; no push (a pushing command is refused).
- Stop cancels a running step too (`_execute` runs under `_stoppable`): the command's group is killed, the step "stopped".
- Approval cards show `ApprovalRequest.shown` / `ToolRegistry.shown_arguments`: fields kept out of the brain's schema
  (`SkipJsonSchema`, Enzo's own pins) are hidden from people and kept in the stored approval.
- Closed open calls store `ToolError(error="not_run")` (`enzo.agent.history.not_run`): reopened chats say "not run", never
  "failed".
- Web Settings (tabs, ADR 0074) also holds "Images and videos" (`Media.tsx`; raising asks via `limitAsks`) and "Code projects"
  (`Projects.tsx`). Diff and money helpers live in `@enzo/chat` (`isDiff`, `diffLine`, `dollarWords`, `reasonOf`). The
  terminal says the model and account only in the status bar; reply text never breaks a sentence across lines.
- Library search by meaning (ADR 0047, migration 0022): `library` chunks are untrusted. `Library(engine, folder, index=…)`
  attaches itself to the index; `Library.refresh` re-reads changed files (stamp, then SHA-256); `Library.check` verifies
  each hit. Recall names documents only (`find(..., outside=True)`). Tests: `tests/library/test_meaning.py`
  (`ConceptEmbedder`, unique folder per test).
- Decks (`enzo.documents.deck`, python-pptx 1.0.2): slides numbered as PowerPoint shows them (title slide = 1). When
  widening layouts, read every placeholder's left/top/width/height before setting any. Tests open files with python-pptx;
  LibreOffice (`soffice --headless --convert-to pdf`) renders them for a visual check.
- macOS `CGWindowListCopyWindowInfo` lists the system's own windows too (the Dock keeps a whole-screen layer in front of every
  app): `enzo.desktop.mac_windows.window_of` marks windows of non-Dock-app processes as `overlay`; `window_at` passes clicks
  through them; `masked_shot` ignores a whole-screen overlay. AX positions, window bounds and Quartz events are all global
  points. Logs: `desktop.shot` (mapping), `desktop.no_window` (point + windows). Test files needing Linux-only packages
  skip at module level, except under `CI` on Linux.
- Phone numbers (ADR 0029, #89): a run of digits is not a phone. `detect.py` flags phone shapes (`+` 8–15 digits, North
  American groups, leading 0 with groups) and numbers the user gave (`Known.phones` via `phones_in`); a bare run only after
  "call/phone/…", never in a page address. Corpus: `tests/privacy/test_phones.py`. Points the user typed
  (`Known.places`, `coordinates_in`, #172) flag outgoing points within `POINT_SLACK` (0.001°); connector arguments
  read a LatLng object as "lat, lng" (`mcp._point`). Corpus and a real Maps call: `tests/privacy/test_points.py`.
- Reconcile on read (ADR 0020 #11): `Memory.outranked` pairs recalled or searched memories whose own vectors are
  `Tuning.same_subject` (0.50, measured in `tests/semantic/same_subject.json`) close (`SemanticIndex.alike` catches up
  first); the user's word outranks Enzo's guess, else the later one. A new `Tuning` field needs a value in `tests/semantic/embedders.py` too. Run real-model tests with
  `ENZO_TEST_MODEL_DIR=~/.local/share/enzo/models` when the model is there.
- Memory recall by words (#90): the message's lexemes are already stemmed, so the query uses `to_tsquery('simple', …)`;
  `'english'` stems them again ("coffe" → "coff") and misses. Eval suite v4: `memory.correction` corrects the user's own
  coffee preference and asks for it indirectly; facts about another person go to People, not memory.
- GitHub MCP list tools send a bare JSON array as `structuredContent` (plus the same JSON as text): `McpResult.data` takes
  any JSON and is dropped when it equals the text. Fine-grained tokens can never read check runs (GitHub App tokens only);
  commit status needs "Commit statuses: read". `explain_refusal` names the missing permission.
- Old tool results are not repeated (ADR 0024 #15, `[context] retire_chars`, `Tool.observes`). Claude 5.5 thinking binds
  its prefix: never edit messages before it client-side; the open turn's views stay until the turn ends. Cost numbers are
  pinned in `tests/compaction/test_cost.py` (update `PINNED` after a deliberate change).
- Guided setup (ADR 0048): `clients/cli/src/Setup.tsx`, texts in `setup.ts`; the gateway's `/setup` remembers completion in
  `setup.json` next to `connections.json`; `/setup/desktop` runs doctor's permission checks; `enzo setup` passes `--setup`. The
  chat stays mounted under the setup, hidden and unfocused (unmounting reorders key handlers; Ctrl+C then quits). CLI test
  fake needs `setup`, `finishSetup`, `desktopPermissions`; `screen(..., { setup: "now" })` opens it.
- The search model is in Enzo's own release (`enzo-model-all-MiniLM-L6-v2-7dbbc90.tar.gz`): release first, then the source;
  `ENZO_RELEASE_BASE` mirrors the release. `install.sh` asks for an arm64 Python on Apple Silicon (#84);
  `server/src/enzo/deploy/install.sh` stays a byte-identical copy. Cloud sessions: the proxy answers
  `GET api.github.com/user` for any token, so a GitHub key check here proves nothing.
- Session approvals (ADR 0049, migration 0023): `SessionRule` / `AlwaysAsks` come from `Tool.session`, `Prepared.session` or
  `Tool.always_asks`; rules live only in `ConversationService.grants` (lost on restart), reach the loop as
  `run_turn(granted=…)`, read live; a call a rule lets through gets its own `scope='rule'` row via `SessionApproved` before
  it runs. Risky commands use `enzo.tools.risky.risk`; anything the privacy check flags never gets a rule.
- Playbooks (ADR 0050): `enzo.skills.user.Playbooks` (`config_dir/skills`, user files override by name); `ToolRegistry.swap`
  rebuilds `use_skill`; `Coach` notes via `service.add_message_notes`; `save_playbook` (toolbox "playbooks") always asks with
  the diff; `read_document(private=)` and `shell_tools`/`code_tools(private=)` keep the settings folder out of reach;
  `ENZO_NO_EDITOR` stops `/playbooks/{name}/open` opening an editor. Tests sharing the DB use unique ask words.
- Cards hide null arguments and, via a params classmethod `shown_fields(arguments)`, fields that do not apply (a page watch
  has no GitHub fields). Terminal replies: `linksOutOfTables` (links.ts) numbers long links in table rows and lists them
  under the table. A `Picker`'s `onLeave` gives typed text back to the input (`Prompt` `restore` / `onRestored`).
- Feed (ADR 0051): each store's `latest(limit)` sits next to its per-chat query (same wording); the seen mark lives in
  `feed.json` (config dir; test `Settings(config_dir=tmp)` or the real one is written). Picker rows that run the same
  command need `Choice.key`. Vite's dev proxy holds the `/events` stream's headers until the first event: count at start
  without waiting for `opened`. Web test fakes need `feed`, `feedSeen`, `events` (`quiet` calls `opened`).
- `tests/pg.py` `TABLES` lists every table a test fills, children first (`media_*`, `library_items` lead).
- Voice notes (`enzo.voice`, ADR 0052, migration 0025): `gpt-transcribe` via `audio.transcriptions.with_raw_response`
  (read `http_response.json()`); `gpt-4o-transcribe`/`whisper-1` are deprecated. The type comes from the bytes
  (`audio_type`); the words go in the message box, never sent on their own; `voice_notes` keeps no words. This FastAPI
  nests included routers (`_IncludedRouter`): check a route over HTTP, not in `app.routes`. Web tests stub
  `MediaRecorder` and `navigator.mediaDevices`; live: Chromium `--use-fake-device-for-media-stream`
  `--use-fake-ui-for-media-stream` and `[voice] base_url` at a mock. `ENZO_VAULT_KEY` must be padded base64. A raw-body
  route that costs money refuses CORS-simple types (none, `text/plain`, forms): a web page could POST them unasked.
- Recordings (`enzo.recordings`, ADR 0078): PyAV (`av`, FFmpeg inside the wheel) reads and cuts them; `pieces()` reads
  `PIECE_SECONDS`/`SEARCH_SECONDS` at call time (tests monkeypatch them to 10/3). Test sounds are tones with silences
  (`tests/recordings/sounds.py`; a fake OpenAI answers each piece with its `pitch`). Join decoded frames once per piece,
  never per frame (quadratic: a 21-minute file hung). `Tool.delivers` reads the brain's own arguments, never the
  pinned ones: a delivered path must follow from what the brain sent (`_target`).
- Daily brief (`enzo.brief`, ADR 0053, migration 0026): a `brief` job kind claimed by the `Briefs` runner worker
  (`claim_tasks(kind="brief")`), put together in code (no model call) through `Sources.call`; outside words pass through
  `brief.compose.shown` (no `[ ] < > `` \`). Gmail lists a conversation's newest message first (maybe the user's own reply: pick by `UNREAD`
  label). An approval resumes in a new request: `resume` restores the turn's origin and zone (`_zone_of` reads the context part). Tests: `tests/brief`
  (`Reader` fake by tool name, `Briefs.settle()`); the `/brief` gateway test reuses `tests.gateway.test_feed.Rig`.
- Installs resolve fresh (no lock): opentelemetry-api 1.46.0 (2026-12-04) broke every FastAPI request (`get_logger`
  TypeError), caught only by the install rehearsal. It is pinned `<1.46` in pyproject until FastAPI catches up.
- In-app updates (`enzo.updates`, `gateway/updates.py`, ADR 0054): `POST /update {version}` installs with `uv tool` and the
  gateway `os.execv`s itself (same pid; the pid file is kept). The terminal app exits 75 → the launcher execs `enzo -c`.
  Tests set `ENZO_UPDATE_CHECK=off` (conftest); `ENZO_UPDATE_URL` points at a stand-in index. Live rehearsal: build two
  wheels with different versions, `uv tool install` from `UV_FIND_LINKS`. uvicorn waits for open streams on a stop:
  `timeout_graceful_shutdown=5`. pgserver never forgets a killed user's pid: `bundled_db.forget_dead_users` at start.
  `kill -0` succeeds on a zombie: check the state (`ps -o stat=`) when timing a stop.
- The sign on the screen (#87, `enzo.desktop.overlay`): a helper process (`python -m enzo.desktop.overlay`, JSON lines in,
  `ok` out) draws the pill and ring; `Desktops(signs=…)` (tests: `FakeSigns`, default `NoSigns`); every sign call runs on the
  desktop thread and checks `task.closed`; screenshots run inside `hidden()`. python-xlib's 16-bit text calls take code
  points, not a str (its stubs are wrong). Real-X11 tests find the sign's windows by the name "Enzo".
- Spending (`GET /usage`, ADR 0055): `enzo.gateway.spending` is a pure function over `Store.calls_between` rows (tests
  share one DB: aggregate in memory; the store test uses 2031 timestamps). Unpriced and plan calls are counted apart,
  never $0. A zone mutant is caught only with a non-UTC `TZ`.
- Ideas (`enzo.ideas`, ADR 0059): rules in `Ideas.add` (one line, ≤300 chars, no secrets, an open duplicate returned);
  the coach keeps its playbook offer as an Enzo idea and skips any ask like one in `Ideas.asks()`. The main chat is
  `conversations.pinned` (partial unique index; `Store.main_chat` retries the race); only the apps' list puts it first
  (`Store.chats(main_first=True)`), chat tools keep recency. `useChat().newChat()` returns the new id, `""` for a fresh
  terminal chat, `null` if it failed: Start makes the chat before marking the idea started. The coach's pre-turn note
  must never raise (it runs before the turn is saved): a refused suggestion is no suggestion. CLI/web test fakes need `ideas`,
  `addIdea`, `closeIdea`, `mainChat`, `pinConversation`.
- Undo (ADR 0056): `Workspace` notes each create/edit/delete in `.enzo/changes.jsonl` (chat from `conversation_var`;
  tests set it with `in_chat()` in `tests/tools/test_undo.py`). `registry.execute` skips `prepare`: a tool that pins in
  `prepare` must refuse an unpinned call itself. Eval suite v5 (`undo_change` in the files toolbox). An undo must be the
  newest change to its path across all chats; edits keep raw bytes (`_atomic_write_bytes`); a failed log write puts the
  file back. `.enzo` is refused in any case (macOS volumes ignore case).
- Origin check (ADR 0058, `enzo.gateway.origin`): POST/PUT/PATCH/DELETE with `Sec-Fetch-Site` cross-site or same-site,
  or an `Origin` other than `http://<Host>` (port included: another localhost port is another program), get a 403 before
  any route; no `Origin` (terminal, SDK, curl) passes; GET stays open (sign-in callbacks). It runs in tests too: a test
  posting with an `Origin` must send the matching `Host`. A JSON fetch from a page is stopped by the browser's preflight
  first: test the check live with a bodyless `mode: "no-cors"` POST.

- Playbook runs (ADR 0060): `enzo.skills.playbook_run` reads `/name` from the message; the steps ride in the context
  part (`run_note`) and `last_playbook` reads its mark from `enzo.agent.prompt.context_part` (the first text part after
  the words; memory and notes ride after it), never from the user's words. The terminal's own commands win a name clash. Waiting messages live in `useChat` (`sendOrQueue`,
  `unqueue`, `queued`), one per chat, and go only when the chat is ready with no open card.
- About you (`enzo.about`, ADR 0061): `config_dir/about.md` rides in the developer message via
  `ConversationService._developer_now()` (install note + `about.note()`), never in the turn or the transcript; a secret or
  over-long file is not sent (`problem`). CLI/web test fakes need `about`, `saveAbout`, `openAbout`.
- About you in the privacy check: `Discretion` reads the `<about_the_user>` block from the turn's own system messages
  (`enzo.about.about_in`), never the file; a turn's developer message is kept per chat (`_developer_at`) so a resume
  after an approval uses the words it started with. `About.read` turns any OSError but a missing file into a `problem`.
- User connectors (`enzo.connectors.custom`, `gateway/custom_connectors.py`, ADR 0062): config in
  `config_dir/mcp-servers.json` (0600), key in the vault as `connector:<name>`; tools via `registry.replace_group`.
  `McpServer.reads` pins which tools may run unasked (what the preview showed, sent back as `reads`; an empty list
  means every tool asks) and `check_reads` sends reads through the privacy check as `search`. Plain `http://` only to
  loopback. stdio: `run_command`'s env allowlist + its key, cwd = the Enzo folder (mkdir'd: a fresh install has none),
  stderr to devnull. Tests: `tests/connectors/notes_server.py` (HTTP with key check/429, or stdio as a script).
  `McpConnector.tools()` records HTTP failures, so a 401 reads "refused the connection (HTTP 401)".
  `RESERVED` must hold every built-in toolbox: `ideas` and `playbooks` are not in `TOOLBOXES` (part of the eval
  fingerprint), so they are listed by hand; `test_wiring` checks every toolbox of the running app is reserved.
  An exception raised inside an MCP `Client` session (`async with`) leaves it as an ExceptionGroup ("could not reach"):
  decide inside, raise after it closes. `Tool.pin` (the installation id) is part of the approval id; a check bumps
  nothing but an add/remove bumps `_generation`, so a slow check never reinstalls a removed server. `/healthz` answers
  anyone: check `launcher.listener_is_mine(port)` before sending the gateway token (the terminal app does not yet).
  Terminal commands with `exact: true` get the typed text (quotes, double spaces), not re-joined words.
- Fork (ADR 0063, `Store.fork`): messages are copied by `INSERT … SELECT` (never parsed, so replay bytes and the
  prompt cache hold); cut only before a user message; open calls at the cut closed as `NEVER_ANSWERED`; copies
  summaries with `made_turn < kept`, the copied calls' `tool_calls`, chat discretion rules and the stored texts the
  kept rows point to (copied by `Store.fork(copy=…)` inside its transaction: a failed copy saves nothing); never
  session grants or the brain ledger. `ConversationService.fork` refuses while `busy` (409). The router hashes
  `ConversationInfo.routes_as` (a fork's `affinity` is the original's id), never `str(info.id)`.
- Memory import (`enzo.memory.importing`, ADR 0064): pure parsing (`candidates`), marks in order secret → instruction →
  known duplicate (`Candidate.memory`) → earlier line (`same_as`) → person; save re-parses the paste with the picked numbers.
  `people.note` returns `added` empty for a fact it knows: count by that. Pydantic `max_length` counts characters, the
  50 KB cap counts bytes: test it with accented text.
- Temporary chats (ADR 0065, `enzo.agent.temporary`): the turn's tools are `registry.without(TEMPORARY_NEVER)` (keeps
  toolboxes; `test_wiring` checks every name exists, so a renamed keeping tool fails loudly); the coach is skipped and
  `TEMPORARY_NOTE` rides instead. Every query that lists or indexes chats must skip `conversations.temporary`
  (`Store.chats`, pin, `_chunk_turns`, stored texts, the Library hook, `user_asks`, `POST /documents?temporary=true`);
  `GET /usage` counts its cost but never sends its name (`temporary`).
  `TemporaryChats` deletes by `greatest(last message, active_at)`; `_claim` touches `active_at` (on the row, so a
  concurrent DELETE re-checks it) and a fork gets a fresh one. Every FK to conversations cascades or sets null, so a
  delete never fails. CLI/web fakes need `keepConversation`.
- Deep research (ADR 0066): `Workflows.finishers[name]` turn a run's result into what the user gets, in code, also on
  stop/fail (a partial, made after the run closes, kept by `set_result`). `enzo.workflows.research` keeps only links to
  pages `read_page` read in the steps' ledgers (`Research.read`) and flags numbers no cited page has. New `Workflow` /
  `Input` fields stay out of `spec()` at their default, or every pinned fingerprint changes. `Flows.ended` returns the
  run as it was when its status matched: re-read it for a result kept after closing.
  The link check rewrites every kept link in one form and makes the rest inert (`_LINKING`, `_spelled_out`,
  repeat until no address): remark-gfm finds addresses in decoded text after any non-alphanumeric (`_` too) and runs
  them to whitespace. Code keeps its text (no tidy, no escapes) but its addresses are still checked. Tests use markdown-it plus a GFM text rule as the oracle; a long read is checked from its stored
  whole copy (`POINTER`).
  A `confirm` workflow is refused at `POST /workflows/{name}/runs`: its yes is the chat card.
- Web looks (ADR 0067): the glass look (12 glass themes with `--blob-*` glows and `--glass`/`--rim`/`--shine`, round
  faces; Recursive code needs `font-variation-settings: var(--mono-axes)`). Colours and fonts are tokens only in `clients/web/src/themes.css` (`[data-theme]`, `[data-type]`);
  a new colour needs a value in every theme, and `appearance.test.ts` checks its contrast. Fonts are bundled
  (`@fontsource-variable/*` pinned exact), never fetched. Vitest reads CSS with `fs` from `process.cwd()` (`?raw` comes back
  empty). A `<fieldset>` lays out as a grid in Chromium: give it the class, not a `[role]` selector.
- Export (`enzo.agent.export`, ADR 0069): pure `chat_markdown` over the stored chat; only a user message's first part is
  their words (the context part and notes follow it). `POST /conversations/{id}/export` saves into `Exports/` and the
  Library (not for a temporary chat). CLI/web fakes need `exportConversation`.
- Project notes (`enzo.coding.notes`): only fenced code steps carry `project_notes` (`exclude_if` drops it when None, so
  results without notes are unchanged); once per project per `turn_var`, taken when the result is made.
- Context meter (`ContextWindow.use`, `service.context`): the same local estimate as `fit`, never a network count;
  the parts are differences of estimates so they add up exactly. A stand-in OpenAI server must answer
  `/responses/input_tokens` with JSON: near a limit the adapter asks for an exact count.
- Logo (ADR 0100, Horizon): `clients/web/public/enzo.svg`, one colour (`#1d1d1f` light, `#f5f5f7` dark by media query);
  the PNG icons are the white mark on the Day sky. `docs/assets/` holds the README copy (keep it identical) and a flat
  one-colour version. The terminal keeps its block wordmark.
- Front page + Workbench (ADR 0067 #11): `Home.tsx` (`FrontPage`, each part loads alone, a failing call is left out) and
  `Workbench.tsx` (`useWide` on `matchMedia("(min-width: 1100px)")`, `Rail`, `Board`). jsdom has no `matchMedia`, so
  tests are narrow by default; wide tests `vi.stubGlobal("matchMedia", …)`. A place renders in the rail or the top bar,
  never both (tests find buttons by name). Web fakes need `conversations`, `brief`, `scheduled`, `helpers`, `watches`.
- Chat search (`GET /conversations/search`, ADR 0070): `SemanticIndex.chats` chunks new turns first, then `find(...,
  floor=tuning.chat_floor)`; the brain's `search_floor` (0.20) lets nonsense match a short chat with the real model.
  Candidates are one piece per chat (`one_per_chat`); the preview line comes from `first_word` (Postgres `ts_debug`,
  same stemming as the search), never substring matching; `chunks.search` skips the "User:"/"Enzo:" labels (0032).
- Web chat history (ADR 0072): the rail pages by `CHATS_PAGE` up to `CHATS_MOST` (= gateway `MAX_LISTED`; older chats
  by search), groups by local day
  (`groupChats`), each row's ⋯ menu renames, pins, deletes. Below 1100 px the same `Rail` is a drawer behind ☰: tests
  reach places with `places.testing.ts` `place(name)`. Playwright names match substrings: pass `exact: true`. The
  drawer is modal (`.stage` `inert`); jsdom has no `inert` property, so tests check the attribute.
- Quiet hours (`enzo.quiet`, ADR 0071): runners that report on their own get `QuietHours.gate()`; the reminder
  `Runner` keeps the plain notifier. The zone is the newest typed message's (`typed_zone`), else the computer's.
  The count of what waited lives in `quiet.json`; the worker's `next_due` keeps an idle gateway up for the note.
  Await the zone before reading `quiet.json`, never between its read and write. Pick DST ends on the UTC timeline
  (both folds). `launcher.release` probes with the gateway token (`_probe_headers`, only to `listener_is_mine`).
  Quiet days and Feed-only kinds (ADR 0095) are in `quiet.json` too (`days`, `feed_only`); the end of quiet is the first
  window-end or local-midnight instant, on the UTC timeline, at which it is neither window nor quiet day. The report
  titles are constants in `schedule/notify.py` (`FEED_KINDS`): use them at a call site, never a new literal.
  It runs on `Runner.clock` (tests drive one clock). `local_zone()` reads `/etc/localtime`, not `TZ`: to fake the
  computer's zone, monkeypatch `enzo.schedule.recurrence.local_zone`. Jobs take their chat from `conversation_var`:
  one made outside a chat (a script) never shows in the Feed.
- Web panels that reload when a chat changes take `version={state.items}` (a new list on each change), never a sum of
  counts: a decision and the reply after it can land in one render and leave the sum where it was.
- Zone databases differ: this cloud container's has no alias files (`Eire`, `US/Eastern`), CI's Ubuntu has them. A test
  that depends on aliases builds its own database and points `zoneinfo.reset_tzpath` at it (`tests/test_quiet.py` `zones`).
- pty journeys: read all output after a pause (loop `select` until quiet), or the screen copy lags behind a spinner; and
  write an escape sequence (`\x1b[A`) in one write, or the app sees a lone Esc.
- `@` files (`enzo.references`, ADR 0076): only paths chosen from the list are attached (`@enzo/chat` `referenced`); a
  fetch is debounced and a result for older words ignored. CLI/web fakes need `findFiles`. `withAttached` takes `{path}`.
- Code undo (`enzo.coding.undo.ProjectChanges`): `code_tools(projects, changes=…)` is required; tests pass a folder
  under `home_tmp`. The log keys by project id and checks the folder. The project write is `_write_bytes` (keeps the mode).
- Unchecked prices (`enzo.agent.grounding`, ADR 0079): only user messages and results of `untrusted_output` tools
  ground a price (cards and memories echo the brain); a tool no longer registered counts as outside. `done.unchecked`
  and stored messages' `unchecked` sit next to `files`/`cards`; `enzo ask` prints the line to stderr.
- Repeats (ADR 0004 #6, `enzo.agent.history.failed_before` / `declined_before`): within one turn, a call equal (name +
  parsed arguments) to one that failed with nothing working since, or one the user declined, is answered before any card.
  Tests that need a tool to fail twice must vary its arguments.
- Google Maps (`enzo.connectors.maps`, ADR 0080): results are never stored. `Tool.unstored` (label) makes
  `ConversationService._save` write a stub (`enzo.tools.unstored`, `[not kept] … {"service": …, "sources": [...]}`) in
  the transcript and the ledger; the whole result lives in `_live` for its turn (restored on `resume`, dropped at the
  turn's end or a new `send`). `build_view` drops replay data after a stub in its own turn; grounding skips such turns.
  Sources ride as `done.sources` / stored `sources` (web: `translate="no"` "Google Maps"). Pro options are dropped from
  Google's schemas (`McpServer.drop`/`narrow`). Tests: `tests/connectors/fake_maps.py` (low-level MCP `Server` with
  Google's own schemas, `maps_tools.json`); a test key of one letter gets redacted inside tool names (use `fake_key`).
  No prompt cache while a request holds a whole result (`ToolResult.unstored`, set by the registry, in memory only;
  `brain.models.cacheable`): Claude drops `cache_control`; an OpenAI brain with `cache_off = true` in brains.toml
  (GPT-5.6 and later only: older models reject it) sends `prompt_cache_options.mode: "explicit"`.
- Backup (`enzo.backup`, ADR 0068): settings are an allowlist (`CONFIG_PARTS`), never the vault, `connections.json` or
  `setup.json`. The load is one `psql --single-transaction` (drop + create `public`, then `pg_restore -f` SQL): a failed
  dump leaves the old data. Tests need their own database (a restore replaces the schema) and `ENZO_DATABASE_URL` so
  `move.tool` picks the system's `pg_dump`; `restore(..., ports=[])` skips the running-gateway check.

## Brain providers and auth (verified 2026-11-17, details in ADR 0001)

- Claude: API key only. Anthropic forbids third-party apps from using Claude.ai subscription login.
- ChatGPT: official "Sign in with ChatGPT" open-source flow (user's plan pays), API key fallback.
- Grok: API key. Subscription OAuth only as an "experimental" adapter.
- Kimi K3 / K3.1: Moonshot API (OpenAI-compatible). Not self-hosted (~1.4 TB weights).
- SDKs checked: `anthropic` 2.9.0, `openai` 3.53.0.

## User testing on Atishay's laptop

- A Claude Code agent on his Mac follows `docs/handoff/laptop-test-agent.md`: it runs Enzo as a user and
  files GitHub issues labelled `user-testing` (bugs) and `idea`. Check those issues at the start of each
  session and fix them through normal PRs. Keep that doc current when features land.

## Status and next steps

- [x] Scaffold: gateway, SDK, web and terminal UIs, CI (PR #1)
- [ ] Spec §1 brain layer, one PR per slice:
  1. [x] Canonical types (`enzo.brain.models`), `BrainProvider` protocol + `tool_call()`, strict
     tool-argument validation, `ScriptedBrain` for tests
  2. [x] Anthropic adapter (`AnthropicBrain`, ADR 0002); live conformance pending an API key
  3. [x] OpenAI Responses adapter (`OpenAIBrain`); live conformance pending a key; plan mode for Sign in with ChatGPT (ADR 0013)
  4. [x] Kimi (Moonshot) and Grok (xAI) configured via `OpenAIBrain` + `base_url` (ADR 0002 #11); verify live
  5. [x] Router, single fallback, budget check, cost accounting (`enzo.brain.router`, `brains.toml`, ADR 0003)
  6. Live conformance (§1.4) on every configured brain: needs API keys
- [ ] Spec §7 tools: [x] typed registry (`enzo.tools`, `@tool`), validation before execution, errors as data,
  timeouts, parallel batches; [x] batch 1 core tools (ADR 0011): `web_search` (Tavily, keyless or key),
  `read_page` (own fetch + SSRF guard), workspace files (list/read/create/edit/delete with approval),
  untrusted-output fence, plain-language approval summaries; [x] batch 2 MCP connectors + GitHub (ADR 0012,
  `docs/connectors/github.md`): schema tools, prepare-before-approval (merge pinned to head + diff), §8.3 stops;
  [x] batch 3 Gmail + Calendar via Google's MCP servers (ADR 0026, `docs/connectors/google.md`): `/login google [read]`,
  exact approval cards, reply recipients pinned, `google_status`; OAuth client choice pending Atishay (built for
  bring-your-own); Google's own confirmations on Enzo's card and Drive (find, read, save a new file; ADR 0026 #10–11); batch 4 [x] memory tools (ADR 0020), [x] reminders (ADR 0021), [x] scheduled agent tasks (ADR 0022)
- [x] Spec §4 agent loop (`enzo.agent`: `run_turn`, approvals, prompt order; ADR 0004)
- [x] Spec §11 persistence base: Postgres store for transcripts, brain/tool call ledgers, approvals (ADR 0005)
- [x] Gateway: conversations, SSE turns, approvals, brain choice, auth (`enzo.gateway`, `enzo.agent.service`, ADR 0006)
- [x] Web chat: streaming, approval cards with exact arguments, brain picker, history (`clients/web`);
  redesigned 2026-11-19: welcome + suggestions, New chat, Accounts side panel, light/dark, phone width
- [x] Terminal chat (`clients/cli`, OpenTUI on Bun), sharing chat state with web via `@enzo/chat`
- [ ] Bring your own account (decision 2026-11-17):
  1. [x] Server: vault, connections index, live key check, `/connections` endpoints (ADR 0009,
     `docs/ops/provider-accounts.md`)
  2. [x] Clients: SDK + `/login` (hidden prompt), `/logout`, `/connections`, `/check`; web Accounts panel
  3. Model catalog and routing (ADR 0010): [x] server: tiers in `brains.toml`, task → tier, spread by
     conversation hash over connected providers, same-tier cross-provider fallback, rules classifier,
     tier pins, `done` names the answering brain; [x] clients: `/models`, `/model` (command table in
     `clients/cli/src/commands.ts`), web Model menu by tier, each live reply names its model
  4. [x] Sign in with ChatGPT (ADR 0013, `/login chatgpt`, web "Continue with ChatGPT"); live flow
     pending on the laptop (cloud blocks auth.openai.com)
- [x] One-line install + release automation (#23, ADR 0016, `docs/ops/release.md`): `install.sh`, `enzo` launcher
  (bundled Postgres, verified terminal-app download, web app served by the gateway), tag → Release workflow →
  GitHub release + PyPI `enzo-agent` (trusted publishing). First release pending Atishay's PyPI publisher setup.
- [x] GitHub connector: issue #2 (live write flow on a sandbox repo still to verify with a real token)
- [x] Terminal redesign (ADR 0017): #35 layout, #34 slash popup + palette, #36 rendering, #40 steps, #44
  offline, #49 usage per reply and per chat (also for reopened chats), `exit`/`quit`/Ctrl+D. Images (#35's
  lower-priority part) still to do.
- [x] v0.1.0 released (Atishay pushes release tags: this session's git proxy refuses tag pushes).
- [x] Laptop retest fixes: #58 new lines (`\` + Enter), #55 typing during approvals, #42 one confirmation
  (PR #59); #57 + #38 fresh starts, `enzo -c`, `/chats` (Ctrl+R), `/rename`, `/delete` to trash (ADR 0018).
- [x] #48 one JSON log per step, rotated file + `enzo logs` (ADR 0019); #43 plan billing on failed calls;
  #56 first-start message, `enzo update` wording, fast `/new`, long links and step times.
- [x] Memory (spec §6.2, ADR 0020): `remember`/`forget`/`search_memory` tools, recall before each
  message, corrections replace, secrets refused, `/memory` + `/forget`, `~/Enzo/Memory.md`; #41 folder named.
- [x] Reminders (spec §9.2/§9.3, ADR 0021): `remind`/`list_reminders`/`cancel_reminder`, wall-clock
  repeats, delivered once (late after sleep), chat timeline + live `/events` + desktop notification,
  gateway stays on in the background while due, `enzo stop`; `/reminders`, `/cancel`.
- [x] Scheduled tasks (spec §9.3, ADR 0022): approved `schedule_task` (a repeat must end; watches have
  `stop_when` + `finish_task`), each run a turn in the task's own chat (`origin = schedule`), outcomes
  reported/quiet/finished/needs_approval/failed, stops after 3 failures, recovered after a restart;
  `/scheduled` (also `/reminders`, `/tasks`), `/events` `task`. Also §12.6 hard boundaries in the rules.
- [x] Memory.md hand edits read back (ADR 0023): changed/added/removed lines become the user's corrections before
  each message; secrets refused and told; malformed edits never lose data; both-changed rules in the ADR.
- [x] Goals (spec §6.4, ADR 0023): `create_goal` / `record_goal_progress` / `close_goal` / `list_goals`, evidence for
  every change, a step never closes a goal, closing cancels linked check-ins (`goal` on remind/schedule_task), open
  goals in each message, read-only `~/Enzo/Goals.md`, `/goals [done]`. Goal tools are in `core_tools` (evals see them).
- [x] Compaction (spec §5, §1.3.5, ADR 0024): local-first token counting (exact count near a limit), per-brain
  budgets from sourced windows in `brains.toml [context]`, summaries of older turns by the chat's own provider
  (structured record, corrections verbatim, invariants in code, migration 0010), long tool results and pastes kept
  as files + `read_stored_output`, a "summarized" line in the chat. Real-model check: `scripts/compaction-check.py`.
- [x] Browser use (spec §7.2.4, §12.3–12.5, ADR 0027): approved once per task (task + exact sites), then steps run
  on their own; buying/paying, sending/posting, deleting, a password/card/one-time code, submitting a form holding
  one or on a checkout page, and leaving the sites each ask with the exact action; "Enzo is using your browser"
  sign, Esc closes it.
- [x] Evals + traces (spec §13, §15.4/§15.5, ADR 0025, `docs/evals.md`): `enzo eval` runs 20 fixed tasks
  (`enzo.evals.suite` v2, `FINGERPRINT` pinned) through the real loop and tools on each connected account's
  everyday brain (`--brain`, `--brain all`, `--task`, `--offline`), in a throwaway DB + workspace, graded from the
  records; `--compare A B` exits 1 on a pass-rate drop; `enzo trace [turn|last]`. Real-brain run pending on the laptop.
- [x] Privacy (spec §12.5/§12.7, ADR 0029): outbound check on everything sent to others (card lines "This includes …"; an ungated search, page address or typed field asks first), discretion rules only from the user's quoted words (`/privacy`, `/privacy lift`, migration 0012), a declined call never runs.
- [x] Search by meaning (spec §6.3, ADR 0030): local all-MiniLM-L6-v2 (ONNX, verified download, off on Intel Macs), chunks of memories/goals/turns/stored texts (migration 0013), hybrid vector + words (RRF), checked against sources; recall adds ≤2 past-chat excerpts within `[context] recall_tokens`; `search_past_chats`; `/memory` + doctor status.
- [x] Helpers (spec §9.5, ADR 0028): `delegate` / `stop_helper`; each helper is a turn in its own chat (origin "brief"), saved step by step, resumed after a restart (then reported interrupted); handoff = notice + `/events` "helper" + fenced report reviewed by an automatic turn (origin "handoff"); two levels (a helper's helper cannot delegate); `ENZO_HELPERS_MAX` / `ENZO_HELPER_STEPS`; `/helpers [stop]`. Migration 0014.
- [x] Watches (spec §9.4, ADR 0031): `watch` / `enable_watch` (two yeses, a dry run shown) / `list_watches` / `cancel_watch`; a page (selector, line, whole), a Gmail search, the calendar, a PR's checks or comments; no model call per check; one wake per change across restarts; a 429 stops that scope; `/watches`, `/enable`, `/cancel`. Migration 0015.
- [x] Images (ADR 0033): image parts in messages and tool results, `[vision.*]` profiles in brains.toml, routing only to brains that can see (an honest refusal before anything is sent), EXIF/GPS stripped, a private store with provenance (§11.2), older images summarized; terminal drag or Ctrl+V, web paste/drop; `browser_screenshot`, `view_image`.
- [x] Always on (`enzo deploy`, ADR 0034, `docs/ops/deploy.md`): over the user's own ssh; systemd user unit + linger or a LaunchAgent; `enzo` reaches it through a shared ssh tunnel; data copied only after a yes; accounts signed in again through the tunnel. Phone access (Tailscale/Cloudflare/none) is Atishay's call. Real VM and Mac pending on the laptop.
- [x] Desktop apps (decision 2026-11-20, ADR 0035, `docs/ops/desktop.md`): approved once per task (`computer_start`),
  irreversible steps ask with the exact action, passwords only from the user's words this turn, screenshots black out
  other apps and password fields, never terminals/browsers/System Settings/password managers; "Enzo is using your
  computer" sign, Esc in Enzo or anywhere stops it; `enzo doctor` checks Screen Recording + Accessibility. macOS
  backend unverified until the laptop test.
- [x] Workflows (spec §9.6, ADR 0032): code-defined plans (`enzo.workflows`), each step a helper with only its own tools
  (`ToolRegistry.only`) and extra approval rules; version + fingerprint pinned by a test; steps record
  input/output/agent/tokens/cost/time; stop, resume after restart; `run_workflow`/`stop_workflow`; `/workflows`, `/run`,
  `/runs`, `/workflows stop`; built-ins: compare-products, inbox-digest, check-my-prs. Migration 0016.
- [x] People and tracked items (spec §6.4, ADR 0036): records with per-fact evidence, corrections replace, ties between
  people, tracked items closed only on evidence, recall by name/alias/relation/meaning, yearly birthday reminders,
  two-way `~/Enzo/People.md`, private details for the outbound check; `/people [name]`, `/tracked [done]`. Migration 0017.
- [x] User-testing backlog: #47 sign-out says exactly what happened (key deleted here, or the sign-in ended or not at
  OpenAI/Google); #37 web replies as safe Markdown (tables, code with copy, links in a new tab).
- [x] `enzo verify` (spec §17, ADR 0037, `docs/verification.md`): 12 checks with evidence, report in `<data>/verify/<run>/`;
  offline (scripted brains) in CI; real-brain rows pending the laptop (#72).
- [x] Spec gaps (ADR 0038/0039): files a reply makes are attached (web card downloads via `GET /files/{path}`, terminal
  `▤` line); `run_command` in the Enzo folder, each command approved with its exact text; skills: five built-in
  playbooks loaded with `use_skill`, each with a "check before done" section. Both are in `core_tools` (eval suite v2).
- [x] Per-task tool selection (spec §3 step 2, ADR 0040): core set (~3.6K tokens) vs all tools (~14K); toolboxes load
  on demand, stable for the prompt cache. Provider-native tool search is the next step.
- [x] Library, goals view, cards, citations, other chats, document reading (spec §10.2/§10.3/§7.2.2, ADR 0042, migration
  0018): delivered files kept in a Library (web panel, `/library`), web Goals panel, `show_card` cards (web + terminal),
  citations `[site/path](url)`, list/read other chats only on the user's own turn (fenced), read PDF/Word (outside the
  Enzo folder asks first), CSV sheets and script-free HTML pages.
- [x] Word and PDF documents (decision 2026-11-30, ADR 0044): made from blocks, edited by block number (versions kept;
  files changed outside Enzo never rewritten), Markdown → .docx/.pdf; same "documents" toolbox as reading.
- [x] Images and videos (decision 2026-11-30, ADR 0045, migration 0019): images via the user's OpenAI (gpt-image-2) or xAI
  key, video via xAI; a card with cost + today's total first; daily limit ($2 default, `/media limit`); realistic images of
  real people refused; provenance in the image store; "media" toolbox. No real provider call yet.
- [x] Telegram: built (ADR 0046), then removed on Atishay's call 2026-12-05 (ADR 0057, migration 0027).
- [x] Coding, minimal (decision 2026-11-30, ADR 0041): granted project folders, search/read, edits with a diff card,
  tests through `run_command`, git status/diff/commit (no push), `fix-code` playbook, `/projects`. Stop now ends a running step.
- [x] Library documents in search by meaning + PowerPoint decks (spec §6.3, §7.2.2, ADR 0047, migration 0022): hybrid
  Library search, documents cited from `search_past_chats`, recall names related documents only; make/edit by slide/read
  .pptx. Polish: web diffs, web Projects and media limit, internal pins hidden, reopened-chat step words, "not run".
- [x] Laptop fixes 2026-12-03: #86 desktop clicks through system overlays, #83, #89 phone check, #90 recall stemming, #85,
  #88 GitHub lists + permissions, #91 compare starts the workflow, #92 old tool results retired (−19 to −47% tokens).
- [x] Guided first run (decision 2026-12-03, ADR 0048): `enzo setup` / `/setup`, each step checked ✓ with Try again/Skip, a
  tour; search model hosted in Enzo's release; #84 arm64 Python on Apple Silicon.
- [x] Three-choice approvals (ADR 0049): once / for this session / decline; risky always asks with the reason shown;
  `/approvals`. User-owned playbooks (ADR 0050): `~/.config/enzo/skills`, suggested from repeated asks, saved only by a diff
  card, `/playbooks`.
- [x] #92 cost: plan replies show what an API key would have cost (`brain_calls.api_cost_usd`, migration 0024), a token
  limit per helper (`ENZO_HELPER_TOKENS`, 1M; the parent reviews a limit stop) with tokens in `/helpers`, and a 20% token
  budget in `enzo eval --compare` (same model only).
- [x] #87 following Enzo in the app: a mid-task card notifies (desktop and browser), rings the terminal bell and stands out;
  "via Enzo's desktop control" on each step; a pill and a ring on the screen (X11 tested, macOS pending the laptop).
  The face in the status bar landed with the persona (ADR 0081).
- [x] Feed (spec §10.1, ADR 0051): `GET /feed` gathers reminders, task/watch reports and how helpers and runs ended across
  chats, newest first, "new" after a seen mark (`feed.json`); terminal `/feed` + "N new in /feed", web Feed panel + badge.
- [x] Voice notes (decision 2026-12-04, ADR 0052): web microphone button, the user's OpenAI key (`gpt-transcribe`), the
  words land in the message box to check, a ledger without words. Speaking back, live voice and the terminal wait.
- [x] Daily brief (decision 2026-12-03, ADR 0053): `set_daily_brief` (asks first; one at a time) and `show_brief`, put
  together in code from the calendar, unread email, what is due, goals and birthdays; chat + feed + notification;
  terminal `/brief`, `/scheduled` "Daily brief". Real Google account pending the laptop.
- [x] Web playbooks panel (ADR 0050): Settings → Playbooks lists, shows, edits (a built-in one as your own copy) and deletes;
  `PUT /playbooks/{name}` saves only over the file the user saw (409) and only a file that loads (422).
- [x] Updates from inside the apps (ADR 0054): a bar in the web app and a top line in the terminal when PyPI has a newer
  Enzo; one click (or `/update`) installs it and both come back on it; refused while Enzo works. PyPI still has only
  0.1.0: a release tag is needed before users see anything.
- [x] Spending (spec §13, ADR 0055): `/usage` in the terminal, Settings → Spending on web: today, 7 and 30 days, what
  Enzo spent on its own, by model, costly chats and by day, in the user's zone; unknown prices and plan calls apart.
- [x] Undo (ADR 0056): `undo_change` takes back Enzo's last change to a file in this chat (an edit, a new file, a
  delete), walking further back on each ask; refused over a later change; a made file asks like a delete.
- [x] Origin check (Atishay 2026-12-05, ADR 0058): a web page on another site can no longer change anything through
  the user's browser (403); the terminal, SDK and Enzo's own web app are unaffected.
- [x] Ideas + main chat (Atishay 2026-12-05, ADR 0059): Ideas hold the user's someday ideas ("idea: …", no date, no
  target) and Enzo's suggestions with why (the coach's playbooks), open until started (a new chat with it in the box) or
  dismissed (never suggested again); one main chat (`/main`, `/pin`, web "Main"), first in `/chats`; fresh starts stay.
- [x] Features from other agents (Atishay 2026-12-05, `docs/research/agent-features-2026-12.md`, ADR 0060): `/name words`
  runs a playbook (its steps sent with the message), and a message sent while Enzo works is never lost (now ADR 0117:
  Enter adds it to the job, Send later/ctrl+s waits; the waiting list is edited, moved and removed from any window).
- [x] About you (EZ-04, ADR 0061): standing instructions in `~/.config/enzo/about.md` (`/about`, web Settings → About you),
  sent with every message in the developer message, never lifting approvals; secrets refused. Claude builds EZ-01, 07, 13, 09
  next.
- [x] Your own connectors (EZ-01, ADR 0062, `docs/connectors/custom-mcp.md`): `/connectors add <name> <url|command>`,
  web Settings → Connectors; tools shown before saving, key in the vault, reads pinned to the preview and checked for
  private details, changes ask; `enzo doctor` checks each. OAuth servers not yet. Next: the delegation backlog `docs/research/delegation-backlog-2026-12.md` (EZ-01…EZ-20, briefs
  for build agents such as Antigravity; Claude reviews their PRs).
- [x] Fork a chat (EZ-13, ADR 0063): `/fork [N]` and web "Fork this chat" copy a chat up to a chosen exchange into
  "<title> (fork)", byte-identical (cache-safe), open approvals closed as "not run", no session grants carried.
- [x] Import memories (EZ-07, ADR 0064): the prompt to ask ChatGPT/Claude/Gemini, the pasted answer read in code (no model
  sees it), a card of rows (secret and order lines never saved, duplicates unticked, people to People), only ticked rows
  saved with "imported from <source>"; web Settings → Memories, terminal `/memory import`.
- [x] Temporary chats (EZ-09, ADR 0065): `/temp` and web "Temporary": no memory, People, goals, ideas or schedules made from
  it, never listed or found by search, deleted 7 days after its last message (Atishay's call: the number); `/keep` keeps it.
- [x] Deep research (EZ-06, ADR 0066): `/research …` or plain words; a card with the questions before any search; steps
  read the web in parallel; a report whose links are only pages it read (checked in code, numbers too), saved in
  `Documents/Research` + Library; a stop gives a "(partial)" report.
- [x] Project notes (EZ-11, ADR 0041 #6): a code project's AGENTS.md (else CLAUDE.md) rides, fenced, with the first
  fenced code step in it each turn; 8 KB cap; a notes file linking outside is never read; `/projects` says "uses …".
- [x] Search your chats (EZ-10, ADR 0070): `/chats <words>` and the web rail's "Search chats" box find a chat by words
  or meaning (stricter floor than the brain's), each once with the line that matched; never temporary chats or the trash.
- [x] Persona (Atishay 2026-12-16, ADR 0081): presets friend (default), aide, playful, plain, or the user's own words
  (`persona.md`), and a name the user picks (product signs keep "Enzo"); it rides in the developer message before About
  you and never lifts approvals. A face shows Enzo's mood (idle, thinking, acting, waiting, away) in the web top bar and
  the terminal header. `/persona`, web Look → Persona, `/persona` endpoints; both files in backups.
- [x] Draft replies ahead (EZ-17, Atishay 2026-12-16: off by default, ADR 0082): turned on by one card or `/brief
  drafts on`; after each brief the `draft-replies` workflow saves up to 3 reply drafts in Gmail, pinned by
  `save_reply_draft` to a recent unread email's sender and thread; never sends; the result lists the drafts saved.
- [x] Phone pings (EZ-20, Atishay 2026-12-16, ADR 0083): off until the user turns them on; a 32-character ntfy
  topic kept in the vault; the phone only ever gets "Enzo has a reminder", "An approval is waiting" or "Enzo has an
  update", under the same rules as desktop notices (quiet hours hold them, "here" stays on this computer). `/phone`,
  web Settings → Phone, `/phone` endpoints, `phone.json` in backups. The web app installs (manifest, a service worker
  that caches nothing).
- [x] Loose ends in the brief (R2-02, ADR 0085): a "Loose ends" part, at most 5 lines: open goals with no progress for
  14 days, tracked items past their date, and unread inbox mail 3 to 14 days old that "Unread email" did not already
  list (read-only, only when Gmail could be read). Free and deterministic, like the rest of the brief.
- [x] What Enzo used (R2-01, ADR 0084): under a reply, "Used 3 memories, 1 past chat"; opening it lists each memory's
  words and each chat's title, read back when shown (a memory forgotten or corrected since never shows its old words).
  Only what survived the recall budget is recorded (`reply_recalls`, migration 0035); web disclosure, terminal lines.
- [x] Exports hide labelled secrets (R2-10, Atishay 2026-12-16, ADR 0087): chat Markdown export runs `hide_secrets`
  (`memory/guard.py`, the same patterns memory refuses): "password: [hidden]", PIN, codes, keys, card and ID numbers,
  in markup and code blocks too; the label stays.
- [x] Restore only own backups (R2-09, ADR 0086): each backup carries an HMAC-SHA256 mark over its manifest, keyed by
  `backup.key` (32 random bytes, 0600, in the settings folder and never in a backup). `enzo restore` refuses an
  unmarked, wrongly marked or foreign backup before anything changes; `--trust` restores one you made elsewhere.
- [x] Pick up the request after a sign-in (R2-03, ADR 0088): a user's turn whose last tool call failed with
  `/login google` or `/login github` waits; when that account connects (within 30 minutes, once, newest only, a newer
  message cancels) the same message runs again as origin `signin` (migration 0036), shown as "Signed in. Carrying on
  with your request". In memory only; approvals ask as usual.
- [x] Keep sensitive topics out of memory (R2-04, Atishay 2026-12-16, ADR 0089): off by default. When on (web
  Memories tab, `/memory sensitive on`, `memory.json`), a `remember` or `note_person` fact the brain marks as health,
  beliefs, politics, sexuality or money owed is refused before anything is written, saying why; what the user types
  (Memory.md, People.md, imports) is never checked. The topic is never stored.
- [x] Login vault (R2-08, Atishay 2026-12-16, ADR 0093): `logins.vault` (0600, never in a backup), unlocked only by a
  passphrase (Argon2id 64 MiB/3 passes; AES-256-GCM per login bound to id, site and username); locked after a restart,
  15 idle minutes or Lock; 5 wrong passphrases refuse for a minute. `browser_logins` lists the page's own logins (no
  password); `browser_sign_in` fills username and password on the exact origin only, asks every time, never presses
  Enter; the brain never sees the password. Web Settings → Logins, `/logins`.
- [x] Running now (R2-06, ADR 0091): `/running` and a web "Running now" panel (rail and drawer, so narrow windows
  too) list helpers and workflow runs at work and the next 5 scheduled items, each with Stop or Cancel (cancel asks
  first). Shared `runningNow` in `@enzo/chat`; built on the existing endpoints, no new store.
- [x] Email Enzo (R2-05, Atishay 2026-12-16, ADR 0090): a Gmail thread the user labels "Enzo" starts a new chat (every
  10 minutes, at most 3 a poll, once per thread: `mail_pickups`, migration 0037). Only the user's own sent messages
  (From = the signed-in address and Gmail's SENT label) instruct; the whole thread is fenced data. The label is left
  alone (read-only scope); every action still asks. Origin `watch`, title "✉️ <subject>".
- [x] Images in the terminal (R2-07, ADR 0092): pictures the user attached or Enzo made show inline through opentui's
  own `<image>` node (Kitty protocol in Kitty, Ghostty and WezTerm; sixel in iTerm2; off in tmux/screen and elsewhere;
  `ENZO_IMAGES=off|kitty|sixel` overrides). Otherwise a dim `[image: <path>]` line. Environment only, no terminal query.
- [x] Nudge controls (R3-02, ADR 0095): quiet days (`/quiet days sat,sun`, `/quiet weekends`, web Quiet days toggles) and
  "Feed only" kinds (`/quiet feed-only watch`, `/quiet notify watch`; brief, watch, email, helper, workflow, task): both
  live in `QuietHours.gate()`, so the desktop and the phone follow. A Feed-only kind never notifies and is not counted;
  reminders and "waiting for you" never are. One "While you were away" note when window and quiet days are both over.
- [x] Quiet memories (R3-01, Atishay 2026-12-17, ADR 0094): a memory can be kept but never brought up unasked: left out
  of the memories recalled with each message; `search_memory` still finds it, labelled `quiet`. Set by the user only
  (web Memories tab "Don't bring up" / "May bring up", `/memory quiet <n>` and `/memory unquiet <n>`,
  `PUT /memory/{id}/quiet`, or the word `quiet` in a Memory.md tag); `remember` can save one quiet. Column
  `memories.quiet` (migration 0038); changing it is in place, and a correction keeps it.
- [x] Log redaction (spec §11.3, ADR 0019): every log line (message, extra fields, error text, traceback) is redacted
  as written: key shapes plus the exact secrets the vault holds (learned on open, get and set; a credential's token
  and key fields, not its email or scopes). Test: store a made-up key, log it, search the file.
- [x] Fallback shown (spec §1.3.4 rule 4, ADR 0003 note 2026-12-17): a reply a fallback brain answered carries
  `usage.fallback` (`answered`, `failed`, `reason`, read from the brain-call ledger, so live and reopened chats match), and
  web and terminal show one quiet line: "Answered by B — A was unavailable (rate limit)." Nothing shows otherwise.
- [x] Sign in to MCP servers (ADR 0098, Atishay 2026-12-17): `/connectors add <name> <url> --sign-in` (web "Sign in"):
  the SDK's OAuth provider, attempt like Google's (`/connectors/sign-in`, `/auth/mcp/`), tokens only in the vault entry
  `connector:<name>`; a refused refresh stops it with "sign in again", and `/connectors check` signs in again.
- [x] One-click connectors (#230 D13): Settings → Connections lists Notion, Linear, Atlassian and Sentry with a
  Connect pill that signs in to the service's own server (ADR 0098) and shows the usual preview before Add. Slack,
  Asana and Home Assistant wait for hand-registered clients or client id documents.
- [x] Gateway token by default (ADR 0097): an installed gateway makes its own token (`gateway-token` in the state dir,
  0600; `ENZO_API_TOKEN` wins) and requires it, as a bearer or the `enzo_session` cookie (a 30-day session, never
  the token: decision 7). Enzo's own programs read it
  (`gateway_token.py`); `enzo token` prints it; `enzo web` signs the browser in with a one-time code
  (`/auth/web-code`, `/auth/web`); the always-on machine's token comes over SSH. `enzo-server` requires it too (`scripts/dev.sh` passes it on); tests: no token.
- [x] Memory writes after outside content (Atishay 2026-12-17, ADR 0096, spec §12.3, §12.4): in a turn that read outside
  content (an `untrusted_output` result or fenced text), `remember`, `note_person` and `create_goal` ask on a card every
  time (flag `asks_after_outside_content`, no session rule); `forget` and `forget_person` always ask and show what goes.
  A no writes and deletes nothing. Hand edits in Memory.md, gateway `DELETE /memory/{id}` and imports are unchanged.
- [x] Session approvals pin the files a command names (spec audit, ADR 0049 note 2026-12-17): `sh build.sh` approved
  for the session asks again once `build.sh` (or any file inside the folder the command names) changes.
- [x] Feed says which cards wait now (reference workspace, #129, ADR 0051 note): each `/feed` item has `card_open`, true
  while its chat (`chat_id`, else `conversation_id`) has an approval waiting by the conversation endpoint's count.
- [x] Eval research.cited (EZ-06, ADR 0066): the eval harness gives a task helpers and the deep-research workflow and
  waits for its run; the task checks the saved report cites only pages `read_page` fetched (suite v7, 21 tasks).
- [x] Calendar clashes in the brief (round 4, ADR 0053 #7): an "Overlapping" section pairs today's timed events
  that overlap (not free, declined, all-day or back-to-back ones), and the headline counts them ("1 clash").
- [x] Browser preview (ADR 0099, reference workspace #129): `GET /conversations/{id}/browser/preview` is one PNG of the
  task's page, blacked out like `browser_screenshot`, never kept; 404 no task, 409 busy/off-site, 429 within 1 s.
- [x] New look design (ADR 0100, docs/design/new-look.md): Home | Chat | Projects over a sky, Light/Dark/Auto,
  Newsreader + Inter + JetBrains Mono; built in six PRs
- [x] New look step 1 (ADR 0100): look.css tokens, CSS sky by hour, Newsreader + Inter + JetBrains Mono;
  14 themes and 5 type styles removed; Appearance is Light, Dark, Auto
- [x] Home board and panels (ADR 0101): Feed, Ideas, Goals, Library, Running pages become Home cards; Enzo
  builds panels as data blocks (no code) on a schedule, after a yes on a preview card. Built in steps 4a–4c.
- [x] New look step 1 (ADR 0100): look.css tokens, CSS sky by hour, Newsreader + Inter + JetBrains Mono;
  14 themes and 5 type styles removed; Appearance is Light, Dark, Auto
- [x] New look step 2 (ADR 0100): floating controls, Chat | Projects capsule, ⌂ Home column and clock, hash
  places, ••• chat menu, Settings as a page of grouped rows (Connections = Connectors + Logins); rail and face gone
- [x] Cards that come to you (ADR 0102): pattern, connection and deadline cards made in code (no model call),
  card states, Reply on a card, an Automations panel. Built as step 4d.
- [x] New look: the Horizon mark (ADR 0100) in enzo.svg, the PNG icons on the Day sky, manifest colours
- [x] New look step 3 (ADR 0100): chat bubbles, Copy/Reply menu, step pills and "Used N tools", table cards, report
  card + reader, image lightbox, keycap approvals, jump to end, 46px glass composer with rotating examples
- [x] Home cards, server (ADR 0102): `/home` has pattern `suggestions` (routine from the asks, no migration),
  `setup.connect` (misses in `home.json`, `POST /home/connect/{service}/dismiss`), `deadline` items in `needs_you`
  (read-only Gmail, cached 3h) and the `automations` panel. Code: `enzo/home/`; tests: `test_home_cards.py`.
- [x] New look step 4c (ADR 0101): Home draws `GET /home` as bands of cards (setup, needs you, today, happened,
  suggestions) and panels with seven block kinds, a ••• menu, chat previews with Add to Home; Feed and Ideas pages gone
- [x] New look step 4d (ADR 0102): Home pattern, connection and deadline cards, working/Done, Automations, Reply.
- [x] New look step 5 (ADR 0099/0100): the browser lens (live frame, 46px lens, large view) and the search overlay.
- [x] New look step 6 (ADR 0100): first run is three Enzo bubbles over the sky (never saved or sent) and one solid
  pill, Connect a model account, then Sign in to Google with Not now (finishes setup); the demo never asks for Google;
  Home's Google and GitHub cards open Settings → Accounts, where those sign-ins live.
- [x] The safety rule for addresses built after outside content (ADR 0104) and the one-click connectors list
  (D13, above).
- [x] Workflow inputs are fenced when the run starts after outside content (ADR 0104 decision 7).
- [x] Hard boundaries pinned in code, face-recognition tools refused (ADR 0105): rules in every brain call.
  Atishay's decisions and manual steps live in #230.
- [x] Web themes (Atishay 2026-12-07, ADR 0067): the Wobble glass logo; twelve glass themes (six light, six dark) plus
  "follow my system" and "follow the day", four round typeface sets chosen apart, bundled fonts, contrast checked by
  test (glows too); web Look panel.
- [x] Front page + Workbench (ADR 0067 #11): an empty chat shows the day (brief, waiting, while you were away, coming up,
  desk); wide windows get chats on the left and a live board on the right (approvals, running work, files made).
- [x] Backup and restore (EZ-02, ADR 0068, `docs/ops/backup.md`): `enzo backup [--to] [--keep]` one checked file (database,
  Enzo folder, kept results, pictures, playbooks, settings; never keys or sign-ins); `enzo restore FILE [--replace]` checks
  the whole archive first, refuses while Enzo runs, backs up before replacing, loads in one transaction.
- [x] Export a chat (EZ-03, ADR 0069): `/export` and web **Export** save the chat as Markdown in `~/Enzo/Exports` and the
  Library (steps, approvals, files, cards in order; never the context part or tool data; keys redacted).
- [x] Context meter (EZ-12, ADR 0024 #16): "context N%" in the terminal status bar and a web meter by the model menu,
  `/context` lists the parts; the figure is `fit`'s own estimate against `compact_at`, and drops after a summary.
- [x] Web chat history (Atishay 2026-12-14, ADR 0072): the whole history in the rail (pages of 50, grouped Today /
  Yesterday / 7 days / 30 days / month), rename, make main and delete per chat, a ☰ drawer on phones; no empty board, no
  Fork on an empty chat.
- [x] Quiet hours (EZ-05, ADR 0071): `/quiet 22:00-07:30`, web Settings → Quiet hours; Enzo's own reports make no
  desktop notification in the window (reminders still do), one "While you were away: N updates" note when it ends.
- [x] Web Settings (ADR 0074): the Accounts panel became Settings, one tab per section (Accounts, About you,
  Connectors, Memories, Spending, Quiet hours, Images and videos, Code projects, Playbooks); only the open tab loads.
- [x] Scriptable `enzo ask` (EZ-14, ADR 0075): one shell reply, piped input, JSON and exit codes.
  `/conversations/last` selects the last ordinary chat. Device `cli-ask` requires individual approvals,
  including on resume. The CLI verifies the gateway listener before sending its bearer token.
- [x] `@` file references (EZ-08, ADR 0076): typing `@pl` in either app lists files in the Enzo folder and granted
  projects (`GET /files?q=`, never hidden, secret or outside files); a chosen one rides as "Attached: <path>".
- [x] Undo in code projects (EZ-19, ADR 0056 #10): `undo_code_change` takes back Enzo's last edit or new file in a granted
  project, byte for byte, refused over a later change; its log and copies live in Enzo's data folder, never the repo.
- [x] Recordings to notes (EZ-16, ADR 0078): drop or name a recording, one card with length and cost, then a transcript
  in `Documents/Recordings` and the Library (cut at pauses into 10-minute pieces, in order; a stop keeps what was paid
  for); `save_action_items` saves tracked items and reminders from one card; `meeting-notes` playbook.
- [x] Unchecked prices (spec §14, ADR 0079): every reply's prices (words and cards) checked in code against what Enzo
  read in the chat and what the user wrote; any found in neither are named under the reply in both apps and `enzo ask`.
- [x] Repeated calls (spec §14 tool loop + approval fatigue, ADR 0004 #6): a call that just failed is not run again unchanged,
  and an action the user said no to is not asked again in the same turn; helpers keep their top chat's privacy rules.
- [x] Stale memory (spec §6.2, §14, ADR 0020 #11): a recalled or searched memory that a later one is about the same
  thing as (the real model's own vectors, measured threshold) says so; the brain uses the later one and asks first
  when the wrong one would matter.
- [x] Google Maps (Atishay 2026-12-15, ADR 0080, `docs/connectors/maps.md`): places, routes and weather with the user's
  own Maps key (`/login maps`), Essentials only (Pro options removed), results never stored (only their sources), the
  sources right under each reply in both apps and `enzo ask`. Real key pending the laptop.
- [x] Home board and panels, server (ADR 0101): `GET /home` composes the bands from the existing stores (feed items newer
  than the seen mark and not dismissed; `home.json` keeps dismissed keys and hidden built-ins). A panel is data: seven
  block kinds in `enzo.panels.blocks` (long strings are cut, extra rows refused). `make_panel` fills a `preview` in
  its own chat once; only `POST /panels/{id}/add` with that preview's token turns it `on` and makes its `panel` job
  (migration 0039; a job kind kept out of `/scheduled` and the feed). `PanelRunner` is a `Runner` worker: a refresh is
  a turn in the panel's chat ended by `show_panel`; no good blocks keeps the old ones and sets `failed` with a reason.
  Tests: `tests/panels`, `tests/gateway/test_home.py`.
- [x] Hosted demo (Atishay 2026-12-18, ADR 0103, `docs/ops/demo.md`): `enzo demo invite|list|revoke|serve`; the
  door (`enzo.demo.door`) maps an invite cookie to that visitor's own `enzo serve --service` on 127.0.0.1, adds its
  gateway token, drops cookies and `Origin`, streams the answer; `ENZO_DEMO=1` leaves out the browser, computer,
  code and media toolboxes and `run_command` and refuses account and machine routes (`enzo.gateway.demo`). Tests:
  `tests/demo`, `tests/gateway/test_demo.py`. Real Oracle VM and Funnel pending Atishay's sign-ups.
- [x] One way to GitHub (Atishay 2026-12-26, ADR 0132): a connected account's tools, else `look_on_github` (reads through the
  user's own `gh`, no shell, a fixed list, github.com only), which says "not connected" when there is no `gh`. Changes go through `run_command`, where git signs in to github.com as `gh`
  does (`enzo.tools.gh_git`: settings for that one command, never the user's own; no `SSH_AUTH_SOCK`).
  Tests never see the developer's `gh` (`_no_gh_of_this_computer` in `tests/conftest.py`).
- Then continue in the order of the spec §17 checklist.
