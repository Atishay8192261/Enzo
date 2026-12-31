<p align="center"><img src="docs/assets/enzo.svg" width="96" height="96" alt="Enzo"></p>

# Enzo

A personal AI agent for research, planning, and coding. Use it from the terminal or browser.
Enzo keeps your workspace and memory on your machine, and Auto routing picks from the models
you connect. Review and approve actions such as sending email, running project commands, and
merging pull requests.

[![CI](https://github.com/Atishay8192261/Enzo/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Atishay8192261/Enzo/actions/workflows/ci.yml) ·
[Latest release](https://github.com/Atishay8192261/Enzo/releases/latest) ·
[PyPI](https://pypi.org/project/enzo-agent/) ·
[Verification](docs/verification.md)

<p align="center">
  <img src="docs/assets/readme-chat.webp" width="820" alt="Enzo in the browser: Home on the left with today's plan, a fare alert, weather and goals; a chat on the right with a flight card to choose from">
</p>
<p align="center">
  <img src="docs/assets/readme-phone.webp" width="260" alt="The same chat on a phone, with the flight card">
  &nbsp;
  <img src="docs/assets/readme-settings.webp" width="320" alt="Settings, with this week's spend under the version">
</p>
<p align="center"><sub>Screens use sample data.</sub></p>

## Quick start

On a Mac with Apple silicon (macOS 14 or newer) or on Linux, run the installer:

```bash
curl -fsSL https://github.com/Atishay8192261/Enzo/releases/latest/download/install.sh | sh
```

Then open a new terminal and start Enzo:

```bash
enzo
```

Already use uv? Run `uv tool install enzo-agent`. On Windows, use WSL. The installer prepares
Python, and Enzo sets up bundled PostgreSQL and fetches the terminal app on first launch.
Connect a [model account](docs/ops/provider-accounts.md) in guided setup and leave routing on
**Auto** for everyday use. Connect Google or GitHub separately for tasks that need those accounts.

Step by step, with what you should see at each point: [Set up Enzo](docs/setup.md). If something
goes wrong: [Troubleshooting](docs/troubleshooting.md).

Enzo runs while you use it, and stays on to finish what it is working on and for the reminders you set. To keep it on all the time
while your computer is awake, run `enzo service install` once (`enzo service remove` undoes it).
For a machine that never sleeps, such as your own server, use [`enzo deploy`](docs/ops/deploy.md).

| Command | What it does |
| --- | --- |
| `enzo web` | Open Enzo in the browser |
| `enzo -c` | Return to your last terminal chat |
| `enzo doctor` | Check the installation and see how to resolve problems |
| `enzo update` | Update your installation |
| `enzo stop` | Stop Enzo until you open it or restart the computer |
| `enzo service remove` | Turn off staying on in the background |
| `enzo service install` | Optional: keep Enzo on all the time on this computer |

## What you can do

- **Research and plan.** Ask for a cited report, save a trip plan to your workspace, or set a reminder.
- **Use your notes across chats.** Grant Enzo read-only access to a folder of Markdown or text.
  Ask a question and check the file and line Enzo cites. [Note folders](docs/adr/0077-read-only-note-folders.md)
- **Work in a code project.** Add a project, review the diff for a proposed edit, and approve test
  commands. Connect GitHub to review a pull request or check CI. [GitHub setup](docs/connectors/github.md)
- **Plan around your calendar.** After connecting Google, ask for tomorrow's schedule or check
  what overlaps. [Google setup](docs/connectors/google.md)

Run a one-shot request from a shell script with `enzo ask`:

```bash
enzo ask "What's on my calendar tomorrow?"
cat notes.txt | enzo ask --json "Pull out the action items"
```

If an action needs approval, the command exits with code 3 and leaves a card in Enzo.
[Script options and exit codes](docs/adr/0075-scriptable-ask.md)

## Architecture and status

The Python gateway coordinates model routing, typed tools, chat and memory storage, background
jobs, and approvals. Terminal and web clients share the same TypeScript SDK.

Enzo is in active development. Releases are available now, with laptop and real-model acceptance
tracked in the [verification report](docs/verification.md) and
[release checklist](https://github.com/Atishay8192261/Enzo/issues/230).

- [Product specification](docs/spec/ENZO_SPEC.md)
- [Architecture and stack](docs/adr/0001-stack-and-architecture.md)
- [Developer laptop testing](docs/handoff/laptop-test-agent.md)

## How I built this

I built Enzo in about a month, starting November 17, 2026, with AI coding agents doing most of the typing.

- **What I did:** wrote the product spec (`docs/spec/ENZO_SPEC.md`), made the design and product calls, reviewed the changes, and ran the real tests on my own laptop and accounts.
- **What the agents did:** Claude Code wrote most of the code, tests and decision records, and Codex handled some fixes and research. Each change went through a pull request with CI.
- **How I kept it honest:** every decision is written down in `docs/adr/` (over 100 of them), the server has about 3,000 tests, and `docs/verification.md` shows which checks ran on real models and which are still open.

## Layout

```
server/        Python agent core + gateway (FastAPI)
clients/sdk/   Typed TS client for the gateway, shared by every surface
clients/web/   Web UI (React + Vite)
clients/cli/   Terminal UI (OpenTUI, runs on Bun)
clients/chat/  Chat state shared by web and terminal
docs/          Spec and architecture decision records
```

## Develop

One command from a clone. It checks your tools, installs dependencies, creates the database,
runs migrations, starts the gateway and opens the terminal app; quitting the app stops the gateway.

```bash
scripts/dev.sh
```

`scripts/dev.sh web` opens the web app instead, `scripts/dev.sh doctor` only checks, and
`pnpm dev` runs the same script. When a tool is missing or the wrong version, it says what to
install and stops.

**Tools it needs:** Node 22.12+ (24 LTS recommended), pnpm via `corepack enable`, Bun 1.4.4
(pinned in `.bun-version`), [uv](https://docs.astral.sh/uv/) (it installs Python 3.13) and
PostgreSQL 16.

- **macOS (Homebrew):** `brew install postgresql@16 && brew services start postgresql@16`. The
  script creates the `enzo` role and database itself, because Homebrew makes your login user a
  database superuser. If backup tests pick up an older `pg_dump`, run
  `export PATH="$(brew --prefix postgresql@16)/bin:$PATH"` before testing. On Apple Silicon,
  use the official arm64 Node installer if an Intel Homebrew cannot build it.
- **Linux (Debian/Ubuntu):** `sudo apt-get install -y postgresql-16`. The script never uses sudo,
  so it prints the two `sudo -u postgres` commands that create the role and database.

## Checks

```bash
cd server && uv run ruff format --check . && uv run ruff check . && uv run mypy src tests && uv run pytest
```

```bash
pnpm check && pnpm typecheck && pnpm test
```
