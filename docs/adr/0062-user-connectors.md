# ADR 0062 — Connectors the user adds (their own MCP servers)

- **Status:** Accepted (2026-12-06). EZ-01 in `docs/research/delegation-backlog-2026-12.md`.
- **Spec:** §8.1–§8.3 (services via MCP; setup docs; rate limits and rejected tokens stop a connector), §12.2–§12.3
  (approvals with exact arguments), §12.5 (private details checked before they leave), §6.2 (keys only in the vault).
- **Builds on:** ADR 0009 (vault), ADR 0012 (MCP connectors, GitHub), ADR 0029 (outbound check), ADR 0039
  (`run_command`'s environment allowlist), ADR 0040 (toolboxes), ADR 0058 (Origin check).

## Context

Enzo ships GitHub, Gmail and Calendar. People use Notion, Linear, Home Assistant, a database, a server they wrote.
Claude Code, OpenCode and Codex let users add any MCP server by URL or command; Enzo could not. The risk is that a
server the user adds is a third party: its tool descriptions, its "read-only" claims and its answers are all
outside Enzo's control.

## Decisions

1. **Only the user adds or removes one, from the apps:** terminal `/connectors add <name> <url|command…>
   [--key] [--header H] [--env VAR]`, web Accounts → Connectors. No tool can add a server, so a page or a document
   cannot plant one; the gateway's Origin check (ADR 0058) stops another website from posting to `/connectors`.
2. **Shown before it is saved:** Enzo connects, lists the tools and shows each one as "only reads" or "changes
   things"; nothing is saved until the user says yes (`POST /connectors/check`, then `POST /connectors`, which
   lists again in case the server changed meanwhile).
3. **Where things live:** the config (name, URL or command, where the key goes, the reads the user saw) in
   `~/.config/enzo/mcp-servers.json` (0600); the key only in the vault (`connector:<name>`), never in the file, a log,
   an error or a reply: a server that echoes its own key (in a result, an error, or its tool listing:
   descriptions and schemas, which reach the card, the logs and the model) has it replaced by
   `[redacted]`, in structured data string by string (numbers stay numbers, the data stays valid). No vault, no key: refused loudly. A settings file that exists but cannot be read is never written
   over: listing, adding and removing say so (422) until the user fixes or moves it; the gateway still starts.
4. **Transports:** streamable HTTP (`https://`, or `http://` only to this computer: 127.0.0.1, ::1, localhost, so a
   key never crosses a network in the clear); the key goes as `Authorization: Bearer <key>` or raw in the header
   the user names. stdio: the command runs in its own private folder (never the Enzo folder, which the file tools write
   without asking: `python -m` and `npx` run what they find in their working folder first; changed 2026-12-18)
   with `run_command`'s environment allowlist (never `ENZO_*` or another provider's key) plus its own key in the
   variable the user names; a process per use, in its own session; its stderr is not Enzo's log. A command with a key
   needs `--env` (it has no default place for one).
5. **Tools work like GitHub's (ADR 0012):** `<name>_<tool>`, one toolbox per server (loaded on demand,
   ADR 0040), strict arguments (nothing outside the schema rides along), outputs fenced as untrusted, every change
   asks with its exact arguments (three-choice approvals, ADR 0049).
6. **Read-only is what the user saw:** a tool runs without asking only if the server marks it read-only now *and*
   it was read-only in the preview the user approved (`Saved.reads`). A tool the server adds later, or relabels from
   "changes" to "reads", asks. "Now" means per call: before a read runs unasked, Enzo lists the tools again in the
   same session and refuses it if the server no longer marks it read-only (a relabel after the yes). Re-checking
   (`/connectors check`) does not widen this; removing and adding again does, with a new preview.
11. **An approval belongs to one installation:** each add gets an id (`Saved.installed`), part of every approval
   id for its tools (`Tool.pin`). Removed and added again under the same name (maybe another server), a pending
   yes for the old one asks again. A check that was still running when the server was removed (or re-added)
   installs nothing.
7. **Reads are checked for private details:** a user server is a third party, so a read's arguments go through the
   outbound check like a web search (ADR 0029): a name from People or About you makes it ask first. Every text
   field counts, lookup-looking ones too (an `owner` may hold a name). (GitHub and Google reads stay in the user's
   own account and are not.)
8. **Failures in plain words:** "refused the connection (HTTP 401)", "did not answer within 20 seconds", "could not
   connect (FileNotFoundError: …)". A rate limit stops only that server for 15 minutes; a rejected key stops it until
   `/connectors check <name>`. Servers are listed in the background at start: a slow one never holds up the
   gateway; one that fails shows why in `/connectors` and its tools are not offered.
9. **Names:** 2–31 lowercase letters, digits or dashes; never one of Enzo's toolboxes, `enzo` or `load`; a server
   whose tool names would clash with Enzo's own, or whose tools Enzo could not offer (a name listed twice, a bad
   schema), is refused before anything is saved. Removing a name that is not one of the user's (`github`) changes
   nothing.
10. **`enzo doctor`** re-checks each server through the gateway (with its token) and says how to fix one that
   fails, or why the gateway refused the list. The token goes only to a port this user's own program listens on
   (`launcher.listener_is_mine`): `/healthz` answers anyone, so another user's program there gets nothing.

12. **The user can turn a tool off (2026-12-18):** `/connectors off <name> <tool>` (`PUT
   /connectors/<name>/tools/<tool>`, `{"on": false}`); the names stay in `Saved.off`. An off tool is never put in
   the registry, so it is neither offered nor run, and it stays off after a check or a restart (the list is read
   again each time tools are installed). The listing still shows it, marked off. A name the server does not list,
   or a server that is not connected, is refused plainly. Removing and adding again starts with every tool on.
   Turning one back on is checked for a name clash first (another group may have taken the name while it was off):
   a clash is refused and nothing is saved. `off` is left out of the file while empty, so an older Enzo still reads it.

## Considered

- **Trust `readOnlyHint` as GitHub does:** a server the user adds can relabel a write as a read after the preview;
  pinning to the preview costs a list of names.
- **A config file the user edits by hand (like Claude Code's `.mcp.json`):** keys would end up in it; the apps keep
  them in the vault and show the tools first.
- **One long-lived stdio process:** faster, but a crashed or hung server would need supervision; a process per use
  is simple and each call is already a network-scale wait.
- **OAuth for HTTP servers (MCP authorization spec):** most servers people add today take a token; OAuth is a later
  step, per server.

## Consequences

- Any MCP server works with Enzo's approvals, privacy check and fencing; Enzo trusts none of its words.
- Setup help: `docs/connectors/custom-mcp.md`.
- Not yet: a web switch for turning a tool off, resources and prompts. (Sign-in for HTTP servers: ADR 0098.)
