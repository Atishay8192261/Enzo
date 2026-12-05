# Features from other agents (2026-12-05)

Atishay asked for features from other open-source personal and coding agents that make Enzo more credible and
usable, without gold plating. This note records what was compared, what was picked, and what was left out and why.

## Compared

- **Personal agents:** [OpenClaw](https://github.com/openclaw/openclaw) ([docs](https://docs.openclaw.ai/automation)),
  [Hermes Agent](https://github.com/NousResearch/hermes-agent)
  ([docs](https://hermes-agent.nousresearch.com/docs/user-guide/features/memory)), [Khoj](https://github.com/khoj-ai/khoj)
  ([features](https://docs.khoj.dev/features/all-features)).
- **Coding agents:** [OpenCode](https://opencode.ai/docs/commands), [Codex CLI](https://github.com/openai/codex)
  ([slash commands](https://github.com/openai/codex/blob/main/docs/slash_commands.md)), [goose](https://goose-docs.ai/).

Read from each project's own README and docs. Enzo already had most of what they offer: memory, playbooks (skills),
scheduling and watches, a daily brief, spending (Hermes `/insights`), undo (Hermes checkpoints and rollback), side
chats, `/copy`, `/retry`, and three-choice approvals with "risky always asks".

## Picked, in order

| # | Feature | Seen in | Status |
| - | ------- | ------- | ------ |
| 1 | Run a playbook as a slash command (`/weekly-review`, `/compare-prices running shoes`) | Hermes (every skill is a `/command`), OpenCode custom commands with `$ARGUMENTS` | Built (ADR 0060) |
| 2 | Send a message while Enzo works: it waits and goes when the reply ends | OpenClaw `/queue`, Codex | Built (ADR 0060) |
| 3 | `/export` a chat as Markdown | Codex `/export`, Khoj shareable chats | Next |
| 4 | Quiet hours: reminders, watches and the brief wait in the Feed overnight | OpenClaw heartbeat `activeHours` | Next |
| 5 | Import memory from ChatGPT or Claude, each memory approved on a card | Hermes `import-agent` | Later |
| 6 | `/fork` a chat to try another direction | Codex | Later (must respect the tool-history rules) |

## Left out

- **Chat channels and skill marketplaces** (OpenClaw, Hermes): Telegram was removed (ADR 0057), and marketplace skills
  are third-party code running with the user's accounts.
- **An AI that approves actions** (Hermes "smart" approvals, goose's adversary reviewer): conflicts with "risky
  actions always ask" (decision 2026-12-03).
- **Docker or cloud sandboxes, several agent profiles**: overkill for one person's private copy.
- **Plan mode** (OpenCode, Codex): Enzo's approval cards already show what will happen before it does.
- **Steering a running step** (Codex: a message typed mid-turn reaches the model at its next step): Enzo's history
  treats every user message as a new turn (compaction cuts, per-turn usage, the playbook coach), and a user message
  between a tool result and the next model call is not equally safe on all four providers (Claude's thinking prefix
  in particular). Instead, a waiting message can be sent at once: Esc stops the reply and sends it. Revisit if the
  queue is not enough in use.

Next round: `delegation-backlog-2026-12.md` widens this to company products and blogs, and turns the picks into build
briefs for other agents (#3–#6 above are EZ-03, EZ-05, EZ-07 and EZ-13 there).
