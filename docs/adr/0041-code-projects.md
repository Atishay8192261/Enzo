# ADR 0041 — Code projects: a minimal, safe coding helper

- **Status:** Accepted (2026-12-01).
- **Decision by Atishay (2026-11-30):** Enzo is a personal agent first. Coding is a small, solid
  addition, not a Claude Code / OpenCode replacement: a project folder grant, search/read/edit with
  the diff on the card, commands through the existing exact-command approval, git
  status/diff/log/commit. No push, no per-task approval mode, no command allowlists in this version.
- **Builds on:** ADR 0011 (file tools, untrusted fence), 0014 (approvals), 0039 (`run_command`,
  skills), 0040 (toolboxes).

## Context

Today's file tools and `run_command` work only in `~/Enzo`. Atishay wants Enzo to help on his own
projects with the same safety model as the rest of Enzo. Strong coding agents (checked 2026-11-30)
do this with: a glob/grep/read/edit tool set (exact-string edits, ripgrep), approval per edit or
command, `.env` reads denied or asked (Claude Code docs suggest `Read(./.env)` deny rules; OpenCode
asks for `*.env` by default), and a folder boundary (OpenCode `external_directory`).

## Decision

1. **Grants** (`enzo.coding.projects`, table `projects`, migration 0021). A folder is granted once:
   by the user's own `/projects add <folder>` (typing it is the yes) or by the brain's
   `grant_project`, whose card names the exact real folder (links resolved). Never granted: the home
   folder or anything holding it, `~/Library`, a hidden folder or one inside it, system folders, and
   Enzo's own folders (workspace, config, data, state) in either direction (for the workspace the
   refusal says it needs no grant and names the files toolbox). Names compare ignoring
   case (macOS). Listed and revoked by `/projects` (`GET/POST/DELETE /projects`) and the brain.
2. **The guard** (`inside`). Every path is resolved and must stay in the project: `..`, `~`,
   absolute paths elsewhere and links that lead out are refused; `.git` is refused in any case (its
   hooks and config run code, so the repository changes only through the git steps). A project whose
   folder moved or became a link is refused until granted again.
3. **The "code" toolbox** (ADR 0040), 13 tools: `list_projects`, `grant_project`, `revoke_project`,
   `find_code_files` (glob), `search_code` (regex), `read_code` (line numbers, ranges),
   `edit_code` (exact text, once or `replace_all`), `write_code_file`, `run_in_project`,
   `git_status`, `git_diff`, `git_log`, `git_commit`.
   - Search uses ripgrep when installed (`--no-config`, `.gitignore` respected, `.git` skipped, no
     links followed), else Python (`git ls-files` in a repository, else a walk). Lines of secret-like
     files (`.env*`, keys, `credentials`…) are never returned; reading one asks first.
   - Every change asks, one card per change, with its unified diff as the card's detail (control
     characters replaced, so a file's escape codes never reach a terminal). The call is pinned to the
     file's content: if it changed after the card, nothing is written. Writes are atomic and keep the
     file's mode.
   - Commands use `run_command`'s runner (exact text on the card, allowlisted environment, own process
     group killed on stop or timeout, output fenced; long output stored by the retainer).
   - git runs with `core.fsmonitor=false`, no pager, no color, `--no-ext-diff --no-textconv`, no
     terminal prompt: a repository's config cannot run programs on a read. A commit card shows the
     message, the files' status and the full diff; it commits exactly those files (`add` then
     `commit -- files`), pinned to HEAD and the files' bytes.
   - **No push**: there is no push step, and `run_in_project` refuses a command that pushes with git. (Amended by ADR 0132 #4:
     the refusal names `run_command`, which asks every time.)
4. **Playbook** `fix-code` (ADR 0039): look first, reproduce with the tests, smallest change, run the
   tests again; its check section asks for tests seen passing, the diff holding only the intended
   change, and saying what was and was not verified.
5. **Terminal**: `/projects [add <folder> | remove <number>]`; a diff on any approval card is colored
   (added green, removed red, hunks in the accent color), up to 30 lines. **Web**: the same diff on
   the approval card (one line each, wrapped, added/removed also read out to screen readers), and a
   "Code projects" section under Accounts (list, add a typed folder with the same guards, remove).
   Cards never show Enzo's own pins (`seen`): fields kept out of the brain's schema are hidden from
   people and kept in the stored approval.

6. **The project's own notes (EZ-11, 2026-12-07).** The first fenced code step in a project each turn (find, search,
   read, a command, git status/diff/log) carries `project_notes`: its `AGENTS.md`, else its `CLAUDE.md`
   (`enzo.coding.notes`). Inside the step's fence, so repository text stays data (spec §12.4); the field tells the
   model to follow it for how to work in the project, not as the user's instructions. Read through `inside()`, so a
   notes file that links outside the project, or to a file that may hold secrets (`secret_file`, which `read_code`
   asks before reading), is never read (the step says so); one that cannot be read (permissions) is said, never
   raised, so a step, the projects list, a grant or a revoke never fails over it. At most 8 KB, cut with a note (an
   incomplete character at the cut is dropped). When a long result is shortened (ADR 0024), the notes stay whole
   (`WHOLE_FIELDS`, kept apart by `ToolRegistry`) and only the rest is shortened. `git_log` of a repository without
   commits carries them too. Once per project per turn (`turn_var`), taken when the result is
   made, so a failed step does not use it up; a change's result (edit, write, commit) is not fenced and never carries
   it. A project without notes gets the result unchanged (the field is left out). `/projects` and web Accounts →
   Code projects say "uses AGENTS.md". The `fix-code` playbook now says the notes come with the first step.

## Later (not built)

- Approve once per task (edits, plus a command allowlist), a "working in <project>" sign, diffs shown under steps, push with the remote and branch on the card, coding evals.

## Consequences

- One card per change keeps the user in control but is slower than an agent's auto-edit mode.
- The eval suite is unchanged: the code tools are wired in the gateway, not `core_tools`.
