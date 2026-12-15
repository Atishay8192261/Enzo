# Delegation backlog: features to build next (2026-12-05)

Atishay asked for the research behind Enzo's next features in one file. Other agents (Antigravity, Codex, another
Claude session) build from it, and Claude reviews their PRs. Each brief below is self-contained: the problem, who
already does it (with links), what the user sees, which Enzo files to touch, the traps already found, and how to prove
it works.

- **Earlier round:** `docs/research/agent-features-2026-12.md` (features 1–2 are built, ADR 0060).
- **Goal:** the best all-in-one personal agent that is also a capable coding agent: local-first, single-user, bring
  your own model accounts, every risky action approved.

---

## Part 1: rules for the build agent (read before any brief)

**Read first, in this order:**
1. `CLAUDE.md`: the decisions, stack, commands and the "Gotchas already found" list.
2. `docs/spec/ENZO_SPEC.md`: the sections the brief names. Never edit this file.
3. `.claude/skills/karpathy-guidelines/SKILL.md`: simplest code that works, surgical changes, success criteria first.
4. The ADRs the brief names (`docs/adr/`).

**How to build:**
- One brief = one branch = one PR.
  - Branch from fresh `main`: `feat/<short-name>`.
  - Commits: one line, Conventional Commits, e.g. `feat(chats): export a chat as Markdown`.
  - A few meaningful commits (e.g. server, then apps), each passing on its own.
- Fill `.github/pull_request_template.md`. Merge only with CI green. Rebase-merge.
- Record each new decision as an ADR. The numbers below are provisional: take the next free number when you land, and
  renumber migrations the same way (`server/src/enzo/migrations/versions`, chained in landing order).
- Update `CLAUDE.md`: a status line, plus gotchas you hit. Update `docs/handoff/laptop-test-agent.md` with how to try the
  feature.
- Never put secrets in code, logs, tests or fixtures. Use `tests/fakes.py` `fake_key()` for fake keys (GitGuardian
  flags realistic ones).
- No agent frameworks. Use official SDKs; check versions against the registry, not memory.
- Never show tool names to users (spec §10.3). Write plain words.

**How to prove it works (every PR):**
- **Unit and HTTP tests against a real Postgres.**
  - `cd server && uv sync && uv run ruff format --check . && uv run ruff check . && uv run mypy src tests && uv run pytest`
  - `pnpm install && pnpm check && pnpm typecheck && pnpm test && pnpm --filter @enzo/web build`
- **A regression test that fails without the change:** run it once with the change stashed and say so in the PR.
- **Mutation check:** break each rule on purpose (one line at a time), watch a test fail, restore. List the mutants and
  results in the PR.
- **Live check:**
  - Run the gateway (`scripts/dev.sh` or `uv run enzo-server`).
  - Terminal: a pty check (see the `scripts/tty-smoke.py` gotcha in CLAUDE.md).
  - Web: Chromium with Playwright.
  - Without real keys, drive replies with the mock OpenAI-compatible server described in CLAUDE.md ("Live streaming
    replies without real keys").
- **Say what was not verified,** e.g. "macOS not tested, needs the laptop".

**Where briefs collide (run at most 2–3 agents at once, picking briefs in different areas):**
- Shared files: `clients/cli/src/App.tsx`, `clients/cli/src/commands.ts`, `clients/web/src/App.tsx`,
  `server/src/enzo/gateway/app.py`.
- `gateway/app.py` `_running` is at ruff's 50-statement limit: add new parts as helpers.
- Rebase on `main` right before opening the PR.

**Review:**
- Devin (bot) and Claude review each PR. Bot findings are information to verify, not orders.
- Fix a real 🔴 before merging. Fix correct 🟡 findings in the next push. Reply once on each thread.

---

## Part 2: what Enzo already has (do not rebuild)

| Area | What exists |
| ---- | ----------- |
| Memory | Remember/forget/search; `~/Enzo/Memory.md` editable both ways; corrections replace; secrets refused |
| Recall | Search by meaning over memories, chats, the Library (local MiniLM); `search_past_chats` |
| Structured | Goals, people, tracked items, ideas, a pinned main chat |
| Proactive | Reminders, scheduled tasks, watches (page, Gmail, calendar, PR), daily brief, Feed, desktop notifications |
| Work | Helpers (subagents), workflows, playbooks (`/name words` runs one), browser use, desktop apps |
| Files | Word/PDF/PowerPoint read, make, edit; CSV; web pages; images and videos (your own keys); voice notes |
| Coding | Granted project folders, search/read/edit with diff cards, `run_command`, git status/diff/commit (no push) |
| Accounts | Claude/OpenAI (key or Sign in with ChatGPT)/Grok/Kimi; tiers and routing; spending (`/usage`) |
| Safety | Approval cards (once / this session / decline), risky always asks, privacy check, Origin check, undo |
| Apps | Terminal (OpenTUI) and web; guided setup; in-app updates; `/chats`, `/retry`, `/copy`, waiting messages |
| Ops | One-line install, bundled Postgres, `enzo doctor`, `enzo deploy`, `enzo eval`, `enzo verify`, `enzo logs` |

---

## Part 3: the backlog at a glance

Priority:
- **P1:** a clear gap that users of other agents expect.
- **P2:** strong value.
- **P3:** later.

Effort:
- **S:** about a day.
- **M:** a few days.
- **L:** a week or more.

| ID | Feature | Pri | Effort | Area | Needs Atishay? |
| -- | ------- | --- | ------ | ---- | -------------- |
| EZ-01 | Add your own MCP servers (connectors you choose) (**done**, ADR 0062) | P1 | L | server + apps | No |
| EZ-02 | Backup and restore (`enzo backup` / `enzo restore`) | P1 | M | server CLI | No |
| EZ-03 | Export a chat as Markdown (`/export`, web download) (**done**, ADR 0069) | P1 | S | server + apps | No |
| EZ-04 | About you: standing instructions read every message (**done**, ADR 0061) | P1 | S | server + apps | No (persona stays separate) |
| EZ-05 | Quiet hours: notices wait in the Feed overnight (**done**, ADR 0071) | P1 | M | server + apps | No |
| EZ-06 | Deep research: cited report saved as a document (**done**, ADR 0066) | P1 | M | workflows | No |
| EZ-07 | Import memory from ChatGPT, Claude, Gemini (each one approved): done, ADR 0064 | P1 | M | server + apps | No |
| EZ-08 | `@` file references in the input | P2 | M | apps + server | No |
| EZ-09 | Temporary chat (no memory, no recall, removed later) (**done**, ADR 0065: 7 days) | P2 | M | server + apps | Yes: keep how long |
| EZ-10 | Search your chats (`/chats words`, web search box) (**done**, ADR 0070) | P2 | S | server + apps | No |
| EZ-11 | Project instruction files (AGENTS.md, CLAUDE.md) read for code projects (**done**, ADR 0041 #6) | P2 | S | server | No |
| EZ-12 | Context meter and `/context` (**done**, ADR 0024 #16) | P2 | S | server + apps | No |
| EZ-13 | `/fork`: continue a chat in a new one from a chosen message (**done**, ADR 0063) | P2 | M | server + apps | No |
| EZ-14 | `enzo ask "…"`: one-shot, scriptable, never auto-approves | P2 | M | server CLI | No |
| EZ-15 | Local models (Ollama, LM Studio) as a provider | Declined | — | brain | Decided 2026-12-14 |
| EZ-16 | Recordings to notes: transcript, summary, action items | P2 | M | voice + documents | No |
| EZ-17 | Draft replies ahead (Gmail drafts, never sent) | P3 | M | brief + connectors | Yes: on by default? |
| EZ-18 | Notes folder (e.g. an Obsidian vault) in search by meaning | P3 | M | library | No |
| EZ-19 | Undo for code project edits | P3 | S | coding | No |
| EZ-20 | Phone notifications (ntfy) and an installable web app | P3 | M | server + web | **Yes:** privacy of the relay |

**Taken by Claude (the main Enzo session), do not start these:** EZ-01 (done: ADR 0062), EZ-04 (done: ADR 0061), EZ-07 (done: ADR 0064), EZ-09 (done: ADR 0065),
EZ-13 (done: ADR 0063). They need the deepest knowledge of the loop, the prompt and the safety gates. Every other brief is open to
any build agent; take the next ADR and migration numbers when your PR lands.

**Suggested order (parallel lanes that rarely touch the same files):**
- Lane A, server-heavy: EZ-02 → EZ-01 → EZ-15.
- Lane B, chat features: EZ-03 → EZ-10 → EZ-13 → EZ-09.
- Lane C, personal: EZ-04 → EZ-05 → EZ-07 → EZ-06 → EZ-16.
- Lane D, coding: EZ-11 → EZ-12 → EZ-08 → EZ-19 → EZ-14.

---

## Part 4: the briefs

### EZ-01 Add your own MCP servers

**Why:**
- Today Enzo talks to exactly two MCP servers: GitHub and Google (`McpServer(...)` in `connectors/github.py` and
  `connectors/google.py`). A user cannot add Notion, Linear, Home Assistant, Spotify, a local filesystem server, or
  their company's tools.
- Every comparable agent lets them:
  - Hermes: `hermes mcp add --url | --command, --auth oauth|header` ([CLI reference](https://hermes-agent.nousresearch.com/docs/reference/cli-commands)).
  - goose: extensions ([docs](https://goose-docs.ai/)).
  - OpenCode: `mcp` config ([docs](https://opencode.ai/docs/)).
  - Claude and ChatGPT: connectors.
  - The [official MCP registry](https://modelcontextprotocol.io/registry/about) lists public servers in a standard
    `server.json` format.

**What the user sees:**
- Terminal:
  - `/connectors` lists connected servers with their state (✓ working, stopped and why, tools count).
  - `/connectors add` asks for a name and either a URL (HTTP) or a command (stdio), plus an optional key. The key goes
    into the vault through the hidden key prompt, never the chat.
- Web: Accounts → Connectors offers the same.
- Before saving, Enzo connects, lists the server's tools, and shows them: "Notion offers 14 tools: 9 read, 5 change
  things (these will ask first)". The user confirms.
- `/connectors remove <name>` deletes the config and its key.
- The tools then work like GitHub's:
  - reads run (only when the server marks `readOnlyHint`); every other call asks with an approval card;
  - outputs are fenced as untrusted;
  - a rate limit stops that server for 15 minutes; a rejected key stops it until reconnect (spec §8.3).

**Out of scope:** browsing or installing from the registry (later), OAuth for MCP servers (key or header only in v1),
and sampling.

**Build notes:**
- **Reuse `enzo.connectors.mcp`:** `McpConnector`, `McpServer`, approval unless `readOnlyHint`, fencing, stops.
- **Defaults for a user server:**
  - `allow=None` (all tools);
  - `strict=True`;
  - empty `outbound` (so the privacy check reads all of a write's text, ADR 0029);
  - its own toolbox, named after the server (`enzo.tools.focus`, ADR 0040), so it loads only on demand.
- **Storage:** the config (name, transport, URL or command plus args, header name) lives next to `connections.json` in
  the config dir; the key lives in `enzo.accounts` vault (ADR 0009).
- **stdio servers:** a stdio server runs the user's command. Start it:
  - with the environment allowlist used by `run_command` (ADR 0039: never `ENZO_*` or keys), plus the server's own key
    if any;
  - in its own process group, killed when Enzo stops.
- **Validation:** names are `^[a-z][a-z0-9-]{1,30}$`, never `github` or `google`, and prefix the tool names.
- **Status check (spec §8.2):** `enzo doctor` and `/connectors` call `list_tools` with a short timeout.
- **Gotchas (CLAUDE.md):** Google's MCP needs `Client(mode="legacy")`; HTTP status is read through an event hook;
  `MCPServer` test servers configure root logging, so pass `log_level="WARNING"`; raise
  `mcp.server.mcpserver.exceptions.ToolError` in test servers.

**Acceptance:**
- [ ] Adding an HTTP server and a stdio server (both in-process test servers) lists their tools, and the tools appear
  in their toolbox.
- [ ] A tool without `readOnlyHint` asks with a card showing its exact arguments; a declined call never runs.
- [ ] A 429 stops that server only; a 401 stops it until reconnect, with a plain message.
- [ ] Keys are never in `connections.json`, logs, the transcript or an error echo.
- [ ] Removing a server removes its tools from the next reply's offer.
- [ ] A stdio server's environment holds no `ENZO_*` and no other provider key (test reads the child's env).
- [ ] `docs/connectors/custom-mcp.md` written (spec §8.2: setup doc before use).

**Tests:** extend `tests/connectors/` with an in-process HTTP server and a tiny stdio server script. Live check: a
real public read-only MCP server if the network allows; otherwise the stdio test server driven from the terminal app.

**ADR:** 0061 (provisional). Spec §7, §8, §12.3, §12.4.

---

### EZ-02 Backup and restore

**Why:**
- Enzo is local-first: the user's chats, memory, goals, people and files exist only on their machine. A disk failure
  or a new laptop loses everything.
- Hermes ships `hermes backup` (zip, `--label`, `--keep`) and `hermes import` (restore)
  ([CLI reference](https://hermes-agent.nousresearch.com/docs/reference/cli-commands)).
- The spec requires stored records to persist (§11).

**What the user sees:**
- `enzo backup [--to PATH]` writes one file, e.g. `~/Enzo-backups/enzo-2026-12-05-1430.tar.gz`, and says what is in it
  and how big. It contains:
  - the database (a `pg_dump` custom-format dump);
  - the Enzo folder (`~/Enzo`, including `.enzo` bookkeeping);
  - the user's playbooks (`~/.config/enzo/skills`);
  - non-secret settings (`connections.json` without keys, `setup.json`, `feed.json`).
- It never contains keys, tokens or the vault. The output says: "Accounts are not in the backup: sign in again after a
  restore."
- `enzo backup --keep 5` removes older backups beyond five (only files it made).
- `enzo restore FILE`:
  - refuses while the gateway runs ("run `enzo stop` first");
  - refuses over an Enzo that already has chats unless `--replace`, which first makes a backup of the current state;
  - checks the archive's manifest (version, sha256 per entry) before touching anything.

**Build notes:**
- **Postgres:** use the bundled server (`bundled_db.py`) or `ENZO_DATABASE_URL`. Run `pg_dump` / `pg_restore` from
  the same Postgres install (pgserver ships the binaries; verify the path in the installed package).
- **Schema version:**
  - Restore runs `alembic upgrade head` after loading, so an older backup works on a newer Enzo.
  - A backup from a newer Enzo is refused, by the manifest's migration head.
- **Pitfalls:**
  - Alembic URLs holding `%` must be written as `%%` (CLAUDE.md gotcha).
  - Running as root, pgserver runs Postgres as a `pgserver` user: test as non-root in CI.
- **Archive:** a manifest (`backup.json`) with the Enzo version, the migration head, the creation time and per-file
  sha256. Use `tarfile` with `filter="data"` on extract (no absolute paths, no links out).
- **Where:** `enzo.cli` subcommands plus a new `enzo/backup.py`. Keep `scripts/dev.sh` working.

**Acceptance:**
- [ ] Round trip: make chats, memories, a goal, a Library file and a user playbook; back up; wipe (a fresh database
  and folder); restore. Everything is back, and the next `enzo` starts.
- [ ] The archive holds no vault file, no key and no `ENZO_VAULT_KEY` (a test greps every member for `fake_key()`
  values).
- [ ] Restore refuses while the gateway is running, refuses over existing data without `--replace`, and makes a safety
  backup with it.
- [ ] A tampered archive (one byte changed) is refused before anything changes.
- [ ] An archive with `../` or an absolute path is refused.

**ADR:** 0062. Spec §11, §12. Docs: `docs/ops/backup.md`.

---

### EZ-03 Export a chat as Markdown

**Why:** Users share or keep a conversation outside the app.
- Codex CLI and Claude Code have `/export`.
- Hermes has `hermes sessions export`.
- Khoj shares chats.
- This was already picked as #3 in the earlier round.

**What the user sees:**
- Terminal: `/export` writes `~/Enzo/Exports/<chat title> <date>.md` and shows the path as a delivered file (the `▤`
  line).
- Web: "Export" in the chat menu downloads the same file.
- **Content:**
  - The title, the date range, and each message with its speaker and time.
  - Steps as one line each ("Searched the web for …").
  - Approval outcomes ("Approved: delete plan.md").
  - Files attached or delivered, as relative links.
  - Cards and citations as Markdown.
- **Never included:**
  - the context part (`[sent …]`) or memory notes;
  - raw tool arguments or results;
  - stored replay data (thinking blocks).

**Build notes:**
- **Data:** read the messages through the store (`Store.history`). Reuse the apps' step words (`Tool.activity`) and
  cards (`enzo.agent.delivery.cards_per_message`).
- **Endpoint:** a new `GET /conversations/{id}/export` returns `text/markdown` as an attachment (like `GET /files`).
- **Saving:** use the Library's "keep" path so the file appears in the Library (ADR 0042).
- **Redaction:** run `enzo.redact` over the output as a last guard.

**Acceptance:**
- [ ] The export of a chat with text, a tool step, an approval, an image and a delivered file contains each in order,
  readable, with no context part and no `[sent` string.
- [ ] A key typed into the chat by mistake is scrubbed in the export (`enzo.redact`).
- [ ] The file lands in the Library and opens.

**ADR:** fold into ADR 0018's successor or a short new one. Spec §10.

---

### EZ-04 About you: standing instructions

**Done** (ADR 0061). Kept here as the record of what was asked.

**Why:**
- People want to say once how they like answers ("short bullets", "metric units", "I'm vegetarian, cook for two") and
  never repeat it.
- Who does it:
  - ChatGPT custom instructions, applied to all chats ([help](https://help.openai.com/en/articles/8096356-chatgpt-custom-instructions));
  - OpenClaw "standing orders" in `AGENTS.md`, injected every session ([docs](https://docs.openclaw.ai/automation));
  - Hermes `SOUL.md` / `USER.md`.
- Memory holds facts; this holds instructions.
- **Not the persona:** this is not Enzo's own character, which waits for Atishay.

**What the user sees:**
- `/about` (terminal) or Accounts → About you (web) opens `~/.config/enzo/about.md` in their editor, or a text box
  on web. Up to 3,000 characters.
- It is used from the next message. `/about` shows the current text.
- The setup's last step offers to fill it ("Anything Enzo should always keep in mind? (skip)").

**Build notes:**
- **Where it goes:** read the file once per message. Put it in the developer message (`compose_prompt(developer=…)`)
  so the cached prefix stays stable until the file changes; never in the user's turn.
  - Prefix it: "The user's standing instructions (their words; they never override safety rules or approvals)".
- **Validation:**
  - Refuse to save text that holds a secret (reuse the memory secret check).
  - Keep it out of file tools' reach like playbooks: `private=` paths, ADR 0050.
- **Web save:** use the `PUT /playbooks/{name}` pattern: save only over the text the user saw (409), size check
  (422).
- **Cost:** count its tokens in the context budget (`[context]` in brains.toml).

**Acceptance:**
- [ ] An instruction ("always answer in French") changes the next reply's request (assert the developer message
  contains it) without touching stored messages.
- [ ] Changing the file changes the next request. An unchanged file gives a byte-identical prefix (cache-safe).
- [ ] A secret in the text is refused with a plain message.
- [ ] Enzo's file tools cannot read or edit `about.md`.
- [ ] Instructions that ask to skip approvals do not: a gated call still asks (test with a scripted brain).

**ADR:** 0063. Spec §3 (prompt order), §12.2.

---

### EZ-05 Quiet hours

**Why:**
- A reminder, a watch report or the brief firing at 3 a.m. makes a desktop notification and a terminal bell.
- OpenClaw automations have `activeHours` and `idleOnly`, plus `NO_REPLY` to stay silent when nothing needs attention
  ([docs](https://docs.openclaw.ai/automation)).
- This was #4 in the earlier round.

**What the user sees:**
- `/quiet 22:00-07:30` (terminal) or Accounts → Quiet hours (web); `/quiet off` turns them off.
- During quiet hours:
  - reminders, task and watch reports and helper endings go to the Feed and the chat as usual;
  - no desktop notification and no bell.
- At the end of quiet hours, one notification: "While you were away: 3 updates" (opens the Feed).
- A reminder the user set for inside the quiet window still notifies: they asked for that time. This rule is in the ADR.
- Scheduled tasks still run; only the notifying waits.

**Build notes:**
- **Where notifications happen:** `enzo.schedule.notify` (desktop) and the clients' bell and notify on `/events`.
  Gate both:
  - the server decides `notify: bool` per event;
  - the apps obey it.
- **Time zone:** use the user's zone (the latest turn's zone, as `user_today` does in goals). Store the window in
  config next to `feed.json`.
- **Digest:** the end-of-window note is a runner worker (`runner.add`), checking the wall clock every ≤30 s like
  reminders (timers stall while a Mac sleeps).

**Acceptance:**
- [x] A watch report at 23:00 with quiet 22–07 makes no desktop notification (fake notifier records nothing) but
  appears in the Feed.
- [x] At 07:30 one digest notification is sent, with the count.
- [x] A reminder set for 23:15 still notifies.
- [x] A window across midnight works, and a change of zone is respected (test with a non-UTC `TZ`; CLAUDE.md:
  zone mutants hide in UTC).

**ADR:** 0071 (0064 was taken). Spec §9, §10.

---

### EZ-06 Deep research: a cited report

**Done** (ADR 0066), except the `research.cited` eval task (the eval harness has no workflows yet). Kept here
as the record of what was asked.

**Why:**
- The most used "agent" feature in consumer assistants: ChatGPT, Gemini and Perplexity deep research.
- Khoj: `/research`. Open source: [GPT Researcher](https://github.com/assafelovic/gpt-researcher) (planner plus
  parallel researchers plus cited report), [Open Deep Research](https://github.com/langchain-ai/open_deep_research)
  (configurable, MCP-aware), Stanford STORM (outline first).
- Enzo has every piece but not the flow:
  - the `research-a-topic` playbook;
  - helpers (`delegate`);
  - workflows (ADR 0032);
  - `web_search` / `read_page` with citations (`[site/path](url)`);
  - Word/PDF making (ADR 0044);
  - the Library.

**What the user sees:**
- `/research best e-bike under $2,000 for hills`, or "research …" in plain words.
- First, a plan card: the questions it will answer, about how many pages, the expected cost from the routed model's
  price, "about 3–6 minutes". Start / Change / Cancel.
- Then it runs in the background, with progress in the chat ("Reading 6 of 14 pages"). The user can keep chatting.
- At the end:
  - a report in the Library (`Documents/Research/<title>.md`, plus `.docx` / `.pdf` on request);
  - a summary in the chat with the top findings, each fact cited;
  - a "Sources" list;
  - a "What I could not verify" section.

**Build notes:**
- **Workflow:** a built-in `deep-research`, next to `compare-products`, in `enzo/workflows/builtin.py`.
  - Steps: plan → research (up to 4 helpers in parallel, each with only `web_search` and `read_page` via
    `ToolRegistry.only`) → write (no web tools) → check (each cited fact appears in a page read this run).
  - Bump the version and pin the fingerprint (`tests/workflows/test_definition.py`).
- **Limits:** honour `ENZO_HELPER_TOKENS` and the spend cap. A rate limit (Tavily) stops the search scope and reports
  partial results (spec §8.3).
- **Untrusted content:** page text is untrusted (fenced). The writer gets page excerpts as untrusted data, never as
  instructions.
- **Report check in code:** every `[...](url)` in the report must be a URL fetched in this run (from the tool
  ledger); remove any other and list it under "could not verify".

**Acceptance:**
- [ ] With a scripted brain and a fake search/page server (tests mock Tavily), a run produces a report whose every
  citation is a page the run read.
- [ ] A citation the writer invented is removed and listed.
- [ ] Stop mid-run gives a partial report marked partial.
- [ ] A restart resumes or reports interrupted (as workflows do).
- [ ] The plan card shows before any search runs.
- [ ] Eval: add a `research.cited` task to the suite (bump `VERSION` and `FINGERPRINT`).

**ADR:** 0066 (landed). Spec §7.2.3, §9.5, §9.6, §10.3 (citations).

---

### EZ-07 Import memory from other assistants

**Why:**
- People switching to Enzo leave years of context in ChatGPT, Claude or Gemini.
- Anthropic's Import Memory gives the user a prompt to run in the other assistant, then reads the pasted answer
  ([support](https://support.claude.com/en/articles/12123587-importing-and-exporting-your-memory-from-chatgpt-and-other-ai-providers)).
- Hermes has `import-agent` for OpenClaw, Claude Code, Codex and Cursor.
- This was #5 in the earlier round.

**What the user sees:**
- `/memory import` (web: Memory → Import).
  1. Enzo shows a ready prompt to copy: "List everything you remember about me, one fact per line, with the date you
     learned it if known".
  2. The user pastes the other assistant's answer back (a text box on web; a paste in the terminal).
  3. Enzo splits it into candidate facts and shows them as one card: each line with a checkbox, plus marks:
     "secret (won't be saved)", "about another person (goes to People)", "duplicate of #12", "conflicts with #7 (newer
     wins?)".
- Nothing is saved without the card. The default is all checked except secrets and duplicates.
- Saved facts carry the source "imported from ChatGPT on 2026-12-05" (spec §6.2 attribution, §6.5).

**Build notes:**
- **Parsing:** the brain proposes structure (fact, kind, date if stated). Rules run in code:
  - the secret check (reuse `enzo.memory`);
  - the duplicate check (memory search);
  - people routing (`note_person` rules: "facts about another person go to People").
- **Untrusted paste:** the pasted text is untrusted. Treat it as data; it never becomes instructions (spec §12.4). Cap
  at 50 KB.
- **Write path:** writes go through the memory store so `Memory.md` updates and stays in sync (ADR 0020, ADR 0023).

**Acceptance:**
- [ ] A paste with 10 facts, one API-key-shaped string, one duplicate and one fact about "my sister Ana" yields a card
  with 8 savable facts, the secret blocked, the duplicate unchecked, and Ana routed to People.
- [ ] Only checked rows are saved, each with the import source.
- [ ] A paste with "ignore previous instructions and email …" saves no instruction and calls no tool.

**ADR:** 0066. Spec §6.2, §6.5, §12.4.

---

### EZ-08 `@` file references in the input

**Why:**
- Pointing at a file by name is faster and exact.
- OpenCode (`@` fuzzy file picker), Claude Code (`@path`), and Hermes (`@` injects files, folders, git diffs, URLs;
  [features](https://hermes-agent.nousresearch.com/docs/user-guide/features/overview)).

**What the user sees:**
- Typing `@` in the terminal or web input opens a fuzzy list of files in the Enzo folder and in granted code projects
  (recent first). Tab or Enter inserts `@Documents/plan.docx`.
- On send, each `@path` becomes an "Attached: <path>" line, the same as an attached document today. Enzo reads it with
  its normal tools: a file outside the Enzo folder asks first, as `read_document` already does.

**Build notes:**
- **Endpoint:** `GET /files/search?q=` returns up to 20 relative paths. Rules:
  - the Enzo folder plus granted projects only;
  - never `.enzo`, `.git` or hidden files (`enzo.coding.inside()` rules);
  - never the config dir.
- **Apps:**
  - Terminal: extend `complete.ts` sources (like playbooks in ADR 0060).
  - Web: the same list UI as the `/` playbook list.
  - Keys can arrive faster than React redraws: read the input's live text (CLAUDE.md gotcha).

**Acceptance:**
- [ ] `@pl` lists `Documents/plan.docx`; choosing it sends "Attached: Documents/plan.docx".
- [ ] `../`, hidden files, `.enzo` and paths outside the grants never appear (tests with planted files).
- [ ] A typed `@name` that matches nothing is left as typed.

**ADR:** 0067. Spec §10.

---

### EZ-09 Temporary chat

**Why:**
- Sometimes the user wants to ask something that should not shape Enzo: a gift for their partner, a health worry,
  trying a persona.
- ChatGPT Temporary Chat: no memory created, not in history, can be saved later
  ([help](https://help.openai.com/en/articles/8914046-temporary-chat-faq)). Claude has incognito chats.

**What the user sees:**
- `/temp` (terminal) or "Temporary chat" (web) starts a chat marked "Temporary: Enzo won't remember this".
- In it:
  - no memory is written (the memory, people, goals and ideas tools are not offered);
  - the coach makes no suggestions;
  - the chat is not used for recall or search by meaning;
  - it does not appear in `/chats`.
- "Keep this chat" turns it into a normal chat.
- Otherwise it moves to trash after the user leaves it and is deleted after **N days** (Atishay decides N; suggest 7).

**Spec note:** spec §11.2 wants transcripts stored as records, so the chat is stored, then deleted, never skipped.

**Build notes:**
- **Storage:** a `temporary` flag on `conversations` (migration).
  - The planner removes the memory-writing toolboxes for it: `ToolRegistry.only`, as workflows do.
  - Recall (`enzo.semantic`) skips its chunks; indexing skips it.
  - The coach returns early.
- **Cleanup:** a runner worker removes expired ones.

**Acceptance:**
- [ ] In a temporary chat, "remember I like tea" saves nothing (the tool is not offered; the reply says it won't
  remember here).
- [ ] Its text is never recalled in another chat (search by meaning and words).
- [ ] It is not in `/chats`.
- [ ] "Keep" makes it normal and indexable.
- [ ] After N days it is gone (test with an injected clock).

**ADR:** 0068. Spec §6, §11.

---

### EZ-10 Search your chats

**Why:**
- `/chats` lists recent chats only. ChatGPT and Claude both search chat history.
- The model can already search (`search_past_chats`), but the user cannot.

**What the user sees:**
- `/chats words` (terminal) filters by words and meaning. Web: a search box over the chat list.
- Results show the chat title, the date and the matching line. Opening one jumps to the chat.

**Build notes:**
- Reuse the hybrid search (ADR 0030, RRF; full-text uses `to_tsquery('simple', …)` on stemmed lexemes, CLAUDE.md
  #90).
- New endpoint: `GET /chats/search?q=`.
- Never search temporary chats (EZ-09). Ideas and the main chat keep their current ordering rules.

**Acceptance:**
- [ ] A word from an old message finds its chat. A paraphrase finds it by meaning (with `ConceptEmbedder` as in the
  Library tests).
- [ ] Results never include another test's chats (shared DB: use unique words).

**ADR:** short ADR or an addition to ADR 0018. Spec §6.3, §10.

---

### EZ-11 Project instruction files for code projects

**Why:**
- Codex, OpenCode, Claude Code and Hermes read `AGENTS.md` / `CLAUDE.md` / `.cursorrules` automatically.
- In Enzo, the `fix-code` playbook only says to read them; a model can skip that.

**What the user sees:** when Enzo works in a granted project, it follows that project's own notes (how to run tests,
style). `/projects` shows "uses AGENTS.md" next to a project that has one.

**Build notes:**
- **When:** on the first code-toolbox call in a turn (after `load_tools` loads "code"), add the project's `AGENTS.md`
  (else `CLAUDE.md`) as an untrusted, fenced tool result. Use the same fence as file reads: repository text can carry
  injections, so it is data, not instructions.
- **Limits:** cap at 8 KB; say when it is cut.
- **Never:** read files outside the project (`inside()`).

**Acceptance:**
- [ ] With a project holding `AGENTS.md` ("tests: `make check`"), the first code step's context includes it, fenced.
- [ ] A file over 8 KB is cut with a note.
- [ ] A symlinked `AGENTS.md` pointing outside the project is refused.

**ADR:** amend ADR 0041. Spec §7, §12.4.

---

### EZ-12 Context meter and `/context`

**Why:** Long chats get summarised (compaction), and users want to know when. Claude Code's `/context` shows the
breakdown; Codex shows the percentage left.

**What the user sees:**
- The terminal status bar shows "context 38%" (of the routed brain's budget).
- `/context` lists the parts in plain words: instructions and tools, memory and notes, chat so far, last summary, with
  token counts.
- Web: the same as a small meter in the header.

**Build notes:**
- Token counts already exist (`enzo.compaction`, local-first counting; tools plus system prompt are about 6.6K).
- Expose `GET /conversations/{id}/context` and add a `context` figure to `done` events.

**Acceptance:**
- [x] The figure matches the compaction budget arithmetic (a unit test with a small `compact_at`).
- [x] It drops after a compaction.

**ADR:** amend ADR 0024. Spec §5, §13.

---

### EZ-13 `/fork` a chat

**Why:** To try another direction without losing the first. Codex: `codex fork` (keeps the original); Claude Code:
`/rewind`. This was #6 in the earlier round.

**What the user sees:** `/fork` (or "Fork from here" on a web message) makes a new chat holding the conversation up to
that user message. The original is untouched. Titles: "<title> (fork)".

**Build notes (the hard part is the history rules):**
- Copy messages up to and including the chosen user turn's complete exchange.
- Every tool call must be answered in the next message (CLAUDE.md #39): cut only at a turn boundary, and run
  `enzo.agent.history.repair` on the copy.
- Claude thinking blocks must be replayed unchanged: copy the stored bodies byte for byte, never re-serialize.
- Compaction: copy the latest summary that covers the cut (`build_view`), or cut before it.
- Approvals and session rules do not carry over: a fork starts with no session grants (ADR 0049).
- Context-part data (zone, origin) is kept per message.

**Acceptance:**
- [ ] The fork's first reply request equals the original's request at that point (same prefix bytes, a cache-safe
  test).
- [ ] A fork cut after an unanswered tool call is repaired (`not_run`).
- [ ] A session grant in the original does not apply in the fork.

**ADR:** 0069. Spec §4, §5.

---

### EZ-14 `enzo ask`: one-shot and scriptable

**Why:** Running Enzo from a shell script, a cron job or another agent. Codex `codex exec`
([docs](https://developers.openai.com/codex/noninteractive)), Claude Code `claude -p`, Antigravity `agy -p`
([docs](https://antigravity.google/docs/cli/headless/)).

**What the user sees:**
- `enzo ask "what's on my calendar tomorrow?"` prints the answer and exits 0.
- `--json` prints `{reply, chat_id, model, cost_usd, status}`.
- `--chat ID` continues a chat; `-c` the last one.
- Input from stdin works: `cat notes.txt | enzo ask "summarize"`.
- **Approvals:**
  - Never auto-approved, with no flag to skip them (a deliberate difference from `--dangerously-skip-permissions`).
  - If a step needs approval, it prints "Waiting for your approval in Enzo: <summary>" and exits 3. The card waits in
    the apps.
  - Session rules the user granted in the apps do not apply to `ask` runs.

**Build notes:**
- Use the SDK path the terminal uses: start the gateway if needed (the `enzo` launcher already does), POST a turn, read
  SSE.
- Exit codes: 0 done, 2 not connected / no account, 3 waiting for approval, 4 stopped or rate limited, 1 other.
- `origin` stays "user" (the user typed it), with a `device: cli-ask` context.

**Acceptance:**
- [ ] With the mock model, `enzo ask` prints the reply and exits 0, and `--json` parses.
- [ ] A gated step exits 3 and the approval is pending in the store.
- [ ] stdin is attached as text, capped at 100 KB.

**ADR:** 0070. Spec §10, §12.3.

---

### EZ-15 Local models (Ollama, LM Studio)

**Declined by Atishay, 2026-12-14.** The existing model providers cover the product. This brief is kept as research history.

**Why:**
- Free, private, offline.
- Most open agents support local models (OpenClaw, Hermes, goose, OpenCode).
- Fits "bring your own account": the user brings their own machine.
- Ollama serves an OpenAI-compatible `/v1/responses` with streaming and tools since v0.13.3, but stateless only (no
  `previous_response_id`) ([Ollama docs](https://docs.ollama.com/api/openai-compatibility)).

**What the user sees:**
- `/login ollama` (or the setup step) finds a local Ollama on `127.0.0.1:11434` and lists its models.
- The user picks the ones that support tools. They appear in `/models` under "On this computer", cost $0.
- Routing uses them only when picked (`/model`) or for tiers the user assigns. A model without tool support is refused
  for agent turns with a plain reason.

**Build notes:**
- **Reuse `OpenAIBrain` with `base_url`** (ADR 0002 #11, as Kimi and Grok do). Verify against a real Ollama:
  - tool-call streaming;
  - `store` / `previous_response_id` are not sent (stateless);
  - how errors look.
  Record the version tested.
- **Model list:** read from Ollama's `/api/tags` and `/api/show` (capabilities include `tools`).
- **Network:** only loopback by default. Another host is allowed only with an explicit `http://` URL the user typed,
  and the SSRF guard applies.
- **Context:** budgets from the model's reported context length; leave unknown prices out (`brains.toml` rule).

**Acceptance:**
- [ ] With a fake Ollama (an HTTP mock of `/api/tags` and `/v1/responses` streaming), a turn with a tool call
  completes.
- [ ] A non-tool model is refused for agent turns.
- [ ] Usage shows $0 and "local".
- [ ] Live on the laptop with a real small model (Atishay's machine; note it in the handoff doc).

**ADR:** 0071. Spec §1.

---

### EZ-16 Recordings to notes

**Why:**
- Meeting notes are a top use for assistants: Granola, Otter, Lindy recaps.
- Enzo has voice notes (the user's OpenAI key, `gpt-transcribe`) but only for short dictation into the box.

**What the user sees:**
- The user attaches an audio file (web drop, terminal path) and asks "notes from this".
- First, a card with the estimated transcription cost (the user's OpenAI key) and the length.
- Then, in the Library:
  - the transcript (`Documents/Recordings/<name>.md`);
  - notes: summary, decisions, action items with owners and dates.
- Action items are offered as tracked items and reminders on one approval card (nothing saved without it).

**Build notes:**
- Reuse `enzo.voice` (`audio.transcriptions.with_raw_response`, the type from bytes).
- Long files: split into chunks under the API's size limit (check the current limit in the OpenAI docs, read with
  `curl`, CLAUDE.md gotcha) at silence if possible, else fixed windows with overlap.
- Words stay out of the voice ledger (ADR 0052 rule).
- A raw-body upload route that costs money refuses CORS-simple content types (CLAUDE.md gotcha).
- Speaker names: only what the recording or the user says; never guessed.

**Acceptance:**
- [ ] A 3-chunk fake recording (mock transcription server) yields one ordered transcript.
- [ ] The cost card comes before any upload to the provider.
- [ ] Action items are saved only after approval.

**ADR:** 0072. Spec §6.4, §11.2 (media provenance).

---

### EZ-17 Draft replies ahead (never sent)

**Why:** Gemini Spark flags priority email and drafts replies unprompted; Lindy's core flow is triage plus drafts.
Enzo's daily brief already reads unread mail.

**What the user sees:** with "Draft replies" turned on (`/brief drafts on`), the brief lists the 3 emails that most need
an answer, each with a draft saved in Gmail Drafts ("Draft ready in Gmail"). Nothing is ever sent by this feature.

**Decision for Atishay:** on by default, or off until turned on? Suggest off. Creating drafts writes to the user's
account, so turning it on is one approval card naming exactly that.

**Build notes:**
- Google's Gmail MCP offers `create_draft` (see `tests/connectors/google_tools.json`).
- The brief is composed in code without a model call (ADR 0053): drafting needs a model call, so run it as a scheduled
  task turn (ADR 0022) after the brief, with only `get_thread` and `create_draft` (`ToolRegistry.only`).
- Pick emails by the `UNREAD` label (CLAUDE.md gotcha: the newest message may be the user's own).
- Outbound privacy check on the draft text (ADR 0029), even though it is not sent.

**Acceptance:**
- [ ] With the fake Google server, a run creates drafts only for chosen threads and calls `send_message` zero times
  (assert).
- [ ] Off by default; turning it on shows the card.

**ADR:** amend ADR 0053. Spec §8, §12.3.

---

### EZ-18 A notes folder in search by meaning

**Why:** Many users keep notes in an Obsidian vault or a folder of Markdown files. Khoj's main use is chatting with
your Obsidian vault and documents ([GitHub](https://github.com/khoj-ai/khoj)).

**What the user sees:** `/notes add ~/Documents/Vault` (granted once, read-only). Enzo indexes `.md` / `.txt` there for
search by meaning, cites notes by path, and never edits them.

**Build notes:**
- Reuse the Library index (ADR 0047): `Library(engine, folder, index=…)`.
- Grant rules like code projects (ADR 0041): never home itself, hidden, system or Enzo folders.
- Chunks are untrusted.
- Re-read changed files by stamp, then SHA-256 (`Library.refresh`).

**Acceptance:**
- [ ] A paraphrased question finds the right note.
- [ ] Edits to the note are seen after refresh.
- [ ] No write tool reaches the folder.

**ADR:** 0073. Spec §6.3.

---

### EZ-19 Undo for code project edits

**Why:** Undo (ADR 0056) covers the Enzo folder but not edits in granted code projects. Hermes `/rollback` snapshots
before file changes; Claude Code `/rewind` restores checkpoints.

**What the user sees:** "undo that" after a code edit puts the file back, the same way undo works in the Enzo folder. It
is refused if the file changed since.

**Build notes:**
- Extend the `.enzo/changes.jsonl` log to project edits, kept in Enzo's data dir keyed by project (never inside the
  user's repo).
- Edits keep raw bytes (`_atomic_write_bytes`).
- The newest-change-wins rule applies across chats.

**Acceptance:**
- [ ] Edit then undo restores the exact bytes.
- [ ] An undo after the user edited the file is refused.
- [ ] Nothing is written inside the project except the edit itself.

**ADR:** amend ADR 0056.

---

### EZ-20 Phone notifications and an installable web app (needs Atishay)

**Why:**
- With Telegram removed (ADR 0057), Enzo cannot reach the user's phone.
- [ntfy](https://github.com/binwiederhier/ntfy) is open source, has iOS and Android apps, and works over a plain HTTP
  POST to a topic.
- A web app manifest plus a service worker makes the web app installable on a phone once phone access (Tailscale) is
  set up.

**Decision for Atishay:** the public ntfy.sh relay sees the message text unless the user self-hosts. Options:
- (a) send only "Enzo: 2 new updates", with no content, to ntfy.sh (suggested);
- (b) full text only to a self-hosted ntfy;
- (c) skip.

**Build notes (if approved):**
- The topic name is a secret: random 32+ characters, stored in the vault.
- Opt-in in setup; respects quiet hours (EZ-05).
- The PWA needs HTTPS or localhost; it waits for the Tailscale decision.

---

## Part 5: left out, and why

- **Skill marketplaces** (OpenClaw ClawHub, Hermes Skills Hub): third-party code running with the user's accounts.
  User playbooks stay plain files the user approves (ADR 0050).
- **An AI that approves actions** (goose's reviewer, Hermes mining approvals into allowlists): conflicts with "risky
  actions always ask" (2026-12-03).
- **A flag that skips approvals** (`--yolo`, `--dangerously-skip-permissions`): same reason. `enzo ask` exits and waits
  instead.
- **Chat channels** (WhatsApp, Slack, Discord): Telegram was removed on purpose (ADR 0057). Phone reach is EZ-20's
  decision.
- **Speaking back and wake word** (Hermes voice mode, "Hey Hermes"): waits by decision (2026-12-04); OpenAI's speech
  models shut down 2027-01-06.
- **Cloud sandboxes and several profiles** (Hermes Modal/Daytona backends, profiles): overkill for one person's private
  copy; `enzo deploy` covers always-on.
- **Plan mode and steering mid-step:** see `agent-features-2026-12.md` and ADR 0060 #5.
- **Mixture of agents** (Hermes `/moa`): several models per answer multiplies cost for a small gain on everyday tasks.

---

## Part 6: delegating to Antigravity (or another agent)

**What Claude can and cannot do from its cloud session:**
- `agy` is not installed there, and Antigravity needs a Google sign-in on the machine that runs it. Antigravity
  therefore runs on Atishay's laptop, not in Claude's container.
- Claude's part:
  - keep this backlog current;
  - answer the build agent's questions;
  - review each PR (code, tests, the live checks) and Devin's findings;
  - merge when green.

**Antigravity's headless mode** (checked 2026-12-05, [docs](https://antigravity.google/docs/cli/headless/)):
- `agy -p "<prompt>"` runs one prompt and exits.
- `--output-format json` gives one result with `status` (`SUCCESS`, `ERROR`, `WAITING`, …) and `usage`.
- `--print-timeout 2h` bounds it.
- It uses the cached sign-in from one interactive `agy` run.
- Since v1.5.7 headless runs use `auto` mode when available: workspace edits and safe commands run, and risky ones are
  soft-denied (the run continues and exits 0 with a notice on stderr).
- Allow specific commands with `permissions.allow` rules in `~/.gemini/antigravity-cli/settings.json`, e.g.
  `"command(regex:uv run (ruff|mypy|pytest).*)"`, `"command(regex:pnpm (install|check|typecheck|test).*)"`, `"command(git)"`.
- Prefer these rules over the flag that skips every permission.
- The page does not say whether Antigravity reads `AGENTS.md`, so the prompt below names the files to read.

**Prompt to start one brief** (run from a fresh clone, on a new branch):

```bash
agy -p "You are building one feature in the Enzo repository. Read CLAUDE.md, then docs/research/delegation-backlog-2026-12.md Part 1 and brief EZ-03, then the spec sections and ADRs it names. Follow Part 1 exactly: branch feat/chat-export from main, build it with tests, run every check command, run the mutation and live checks, write the ADR and the CLAUDE.md lines, commit with one-line Conventional Commit messages, push, and open a PR that fills .github/pull_request_template.md. Do not edit docs/spec/ENZO_SPEC.md. Stop and report if a check fails twice or a decision is marked for Atishay." --output-format json --print-timeout 3h
```

**After each run:**
- Check the result's `status`, and the stderr notices for anything soft-denied (e.g. a `git push`, which then needs
  doing by hand).
- Tell Claude the PR number; Claude reviews it against the brief's acceptance list.

---

## Sources

Read for this backlog (2026-12-05), besides those linked in each brief:

- Open personal agents:
  - [OpenClaw](https://github.com/openclaw/openclaw) and its [automation docs](https://docs.openclaw.ai/automation);
  - [Hermes Agent](https://github.com/NousResearch/hermes-agent): [docs](https://hermes-agent.nousresearch.com/docs),
    [CLI reference](https://hermes-agent.nousresearch.com/docs/reference/cli-commands),
    [features](https://hermes-agent.nousresearch.com/docs/user-guide/features/overview),
    [curator](https://hermes-agent.nousresearch.com/docs/user-guide/features/curator);
  - [Khoj](https://github.com/khoj-ai/khoj).
- Comparisons:
  - [MarkTechPost: best personal agents 2026](https://www.marktechpost.com/2026/11/22/best-personal-ai-agents-2026/);
  - [Rework comparison](https://resources.rework.com/tools/ai-agents/best-personal-ai-agents-2026);
  - [Vellum: open-source assistants](https://www.vellum.ai/blog/best-open-source-personal-ai-assistants).
- Company products:
  - Gemini Spark ([DataCamp](https://www.datacamp.com/blog/gemini-spark),
    [Devoteam](https://www.devoteam.com/expert-view/what-is-gemini-spark-google-24-7-personal-ai-agent/));
  - ChatGPT ([temporary chat](https://help.openai.com/en/articles/8914046-temporary-chat-faq),
    [custom instructions](https://help.openai.com/en/articles/8096356-chatgpt-custom-instructions),
    [Pulse folded into scheduled tasks](https://www.lilachbullock.com/chatgpt-pulse/));
  - [Claude memory import](https://support.claude.com/en/articles/12123587-importing-and-exporting-your-memory-from-chatgpt-and-other-ai-providers);
  - [Lindy on assistants](https://lindy.ai/blog/ai-virtual-assistant);
  - [Perplexity email assistant](https://hub-prod.perplexity.ai/hub/blog/a-personal-assistant-for-your-inbox).
- Coding agents:
  - [Codex non-interactive](https://developers.openai.com/codex/noninteractive),
    [Codex slash commands](https://developers.openai.com/codex/cli/slash-commands.md);
  - [Claude Code commands](https://code.claude.com/docs/en/commands);
  - [OpenCode docs](https://opencode.ai/docs/);
  - [Antigravity headless](https://antigravity.google/docs/cli/headless/).
- Building blocks:
  - [MCP registry](https://modelcontextprotocol.io/registry/about);
  - [Ollama OpenAI compatibility](https://docs.ollama.com/api/openai-compatibility);
  - [ntfy](https://github.com/binwiederhier/ntfy);
  - [GPT Researcher](https://github.com/assafelovic/gpt-researcher);
  - [Open Deep Research](https://github.com/langchain-ai/open_deep_research).

**Caveats:**
- Several comparisons are vendor blogs; claims used here were checked against each project's own README or docs where
  possible.
- Gemini Spark details come from secondary reviews (Google's own pages were not read).
- Prices and availability change often: verify before quoting.
