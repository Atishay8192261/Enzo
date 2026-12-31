# Enzo

**A private, local-first personal AI agent.** Enzo runs on your own computer, uses your own model
accounts (sign in with your ChatGPT plan, or bring a Claude, OpenAI, Grok, Kimi or Gemini API key), and
keeps your data on your machine. It chats, searches the web, reads pages, works with files in
`~/Enzo` and with GitHub, and asks before anything that can't be undone.

## Install

```bash
curl -fsSL https://github.com/Atishay8192261/Enzo/releases/latest/download/install.sh | sh
```

Or, if you already use [uv](https://docs.astral.sh/uv/):

```bash
uv tool install enzo-agent
```

Nothing else to install: Python, the database (Postgres with pgvector) and the terminal app come
with it. It runs on a Mac with Apple silicon (macOS 14 or newer) and on Linux (x64 or arm64). On
Windows, use WSL.

## Use

```bash
enzo            # the terminal app, in a new chat
enzo -c         # the terminal app, in your last chat (ctrl+r there lists them all)
enzo web        # the web app, in your browser
enzo doctor     # check the installation; each problem comes with a fix
enzo logs       # what Enzo did, one line per step (-f to follow; never what was said)
enzo stop       # turn off Enzo left running in the background for what you scheduled
enzo update     # the latest release
```

In the app, connect a model account first: `/login chatgpt` uses your ChatGPT plan (no API key),
or `/login anthropic`, `/login openai`, `/login xai`, `/login moonshot`, `/login gemini` with a key. Keys and
sign-ins are kept in your system keychain, never in files or chats.

Enzo remembers what you tell it about yourself across chats (preferences, people, decisions).
`/memory` shows what it remembers and where each fact came from, `/forget` removes one, and
`~/Enzo/Memory.md` is a readable copy. To change a memory, just tell Enzo. It never keeps
passwords, keys, codes or card numbers. To keep a memory but never have Enzo bring it up unasked,
make it quiet: `/memory quiet <number>` (`/memory unquiet <number>` undoes it), the "Don't bring
up" button on the web Memories tab, or add the word `quiet` to its tag in Memory.md
(`_(you said, 20 Nov 2026; quiet; #12)_`). Enzo still finds it when you ask about it.

Ask Enzo to remind you ("remind me Friday at 9 to call mom", "every weekday at 9 to check
email"): it arrives in the chat and as a desktop notification. Ask it to do something on its own
("every morning at 8 until Friday, check the weather and tell me"): you approve the exact plan once,
and each run reports back the same way. If you quit `enzo` while
reminders or scheduled tasks are still to come, Enzo stays on in the background for them and then
stops by itself; `enzo stop` turns it off. `/scheduled` lists them and `/cancel` removes one.

## Where things live

| What | Where |
| --- | --- |
| Your files | `~/Enzo` |
| What Enzo remembers (readable copy) | `~/Enzo/Memory.md` |
| Conversations and memory (database) | `~/.local/share/enzo/postgres` |
| Settings, accounts index | `~/.config/enzo` |
| Log (`enzo logs`) | `~/.local/state/enzo/logs/gateway.log` |

To remove Enzo: `uv tool uninstall enzo-agent`, then delete the folders above if you want your
data gone too.

## Testing on macOS

On macOS, use a fresh temporary directory in your home folder so the coding tests can grant
their scratch repositories. Run from `server/`:

```bash
enzo_test_dir="$(mktemp -d "${HOME}/enzo-pytest.XXXXXX")"
uv run pytest --basetemp "$enzo_test_dir"
```

## Learn more

Source, documentation and issues: <https://github.com/Atishay8192261/Enzo>. Licensed under
Apache-2.0.
