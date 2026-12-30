# Set up Enzo

From nothing to your first answer: install, first run, a model account, the optional accounts, and a
check. Stuck at any step? See [Troubleshooting](troubleshooting.md).

**You need:**

- A Mac with Apple silicon (M1 or newer) and macOS 14 or newer, or Linux on an x64 or arm64
  processor. On Windows, use WSL and run everything inside it.
- A model account: a ChatGPT plan, or an API key from Anthropic (Claude), OpenAI, xAI (Grok) or
  Moonshot (Kimi). Enzo ships no model and has no demo mode. Your plan or your key pays.

## 1. Install

Run this as yourself, not with `sudo`:

```bash
curl -fsSL https://github.com/Atishay8192261/Enzo/releases/latest/download/install.sh | sh
```

It installs uv if you don't have it (uv brings Python), then Enzo, all inside your home folder.
Every package is checked against the SHA-256 the release pins before anything is installed. The
output looks like this:

```text
Installing Enzo…
Using uv at /home/you/.local/bin/uv
Downloading Enzo and checking every file against the SHA-256 this release pins…

Enzo is installed. Start it with:  enzo
Check everything with:  enzo doctor
```

If it says `Open a new terminal (or run: export PATH=…)`, do that first: the `enzo` command is in
`~/.local/bin`, which your shell doesn't know about yet.

Running the same command again updates Enzo. Your chats and settings stay.

Already use uv? `uv tool install enzo-agent` works too, but it takes the newest version of every
package instead of the versions a release was tested with. The curl command is the tested path.

## 2. First run

Pick the terminal or the browser. Both use the same Enzo and the same chats.

### In the terminal: `enzo`

The first `enzo` downloads the terminal app once per version (about 134 MB), then opens the guided
setup (shown here as plain text):

```text
Downloading Enzo's terminal app (134 MB, once per version)…

Set up Enzo   step 1 of 4
● Model ○ Search ○ Google ○ GitHub

Your model account
Enzo thinks with your own model account: your ChatGPT plan or your key pays,
and Enzo ships no model.
› 1. Sign in with ChatGPT     your ChatGPT plan pays
  2. Claude API key           paste a key (hidden)
  3. OpenAI API key           paste a key (hidden)
  4. Grok (xAI) API key       paste a key (hidden)
  5. Kimi (Moonshot) API key  paste a key (hidden)
  6. Skip for now             Enzo can't reply until a model account is connected
↑↓ choose · enter pick · esc skip the rest · ctrl+d quit
```

The steps after the model are optional, and each one can be skipped: web search, Google, GitHub,
and on a Mac a fifth step for its apps. Run `enzo setup` (or `/setup` in the app) to go through
them again later.

### In the browser: `enzo web`

`enzo web` starts Enzo and opens it in your browser, already signed in. You can close the terminal: Enzo stays on in the
background and starts with your computer, so reminders and jobs keep going. The switch is in Settings, About Enzo, or
`enzo service remove`.
Over SSH, in WSL or with no desktop, no browser can open: `enzo web` then prints a sign-in link instead.
It works once, for a minute; run `enzo web` again for a new one.

The first visit walks you through **Wake Enzo up**, your name, **Give Enzo a brain**, **Make Enzo
yours** (Google, GitHub, phone pings) and a first ask. Every step has a skip, and **Skip setup**
ends it.

<p align="center">
  <img src="assets/setup/web-first-run-brain.webp" width="640" alt="The web first run on the step Give Enzo a brain, with Continue with ChatGPT, Use another account or an API key, and Later">
</p>

### The first start takes longer

The first time Enzo starts, it sets up its own database and downloads two things once: a portable
build of its search extension and the 83 MB search model (it runs on your computer, nothing is sent
anywhere). Until they are in place, Enzo finds memories and old chats by their words instead of by
meaning. Later starts are quick.

## 3. Connect a model account

- **ChatGPT plan:** pick **Sign in with ChatGPT** (terminal) or **Continue with ChatGPT** (web). A
  browser tab opens on OpenAI's sign-in page. Sign in and allow Enzo. OpenAI may say it "has not
  verified this agent". That is expected for an app you run yourself.
- **API key:** pick the provider and paste the key. Only dots are drawn. Enzo checks the key, then
  keeps it in your system keychain, or in an encrypted file where there is no keychain.

Later, in the terminal app: `/login chatgpt`, `/login anthropic`, `/login openai`, `/login xai`,
`/login moonshot`. `/connections` lists them and `/logout <provider>` removes one. In the web app,
it's **Settings → Accounts**.

Leave the model on **Auto**: Enzo picks from the accounts you connected. Details, usage limits and
signing out: [Provider accounts](ops/provider-accounts.md).

## 4. Optional accounts

| Account | What it adds | How |
| --- | --- | --- |
| Tavily (free) | More web searches. Search works without it, but searches without an account run out fast. | `/login tavily`, or Sign in with Tavily in the setup's Search step: your browser opens Tavily's page. A key works too: `/login tavily key` |
| Google | Read Gmail, Calendar and Drive. Sending, changing or saving waits for your yes. | Google's quick setup (about 2 minutes), then paste the client ID and secret: [Google setup](connectors/google.md) |
| GitHub | Issues, pull requests and CI on the repositories you pick. Every write waits for your yes. | `/login github`, then pick the repositories (from 0.4.2; before that, a fine-grained token): [GitHub setup](connectors/github.md) |
| Mac apps | Enzo can click and type in your Mac's apps, after your yes for each task. | Two switches for Enzo in System Settings; the first task opens the page: [Desktop apps](ops/desktop.md) |

On the web, the Google card in **Settings → Accounts** shows the same quick setup as steps, with a box
for the client ID and one for the secret:

<p align="center">
  <img src="assets/setup/web-google-setup.webp" width="320" alt="The Google card in Settings, Accounts: five quick setup steps, a client ID box, a hidden secret box and Connect, then the steps by hand">
</p>

## 5. Check it: `enzo doctor`

`enzo doctor` checks the install and says how to fix what it finds. Each line starts with ✓ (fine),
· (worth knowing) or ✗ (a problem, with the fix). It exits with 1 when any line is ✗.

On a Linux machine after the first start, with no account connected yet, it looked like this:

```text
Enzo 0.4.0 · Python 3.13.18 · linux-x64
· Terminal app: downloads on the first `enzo` (linux-x64)
✓ Web app: built in (`enzo web`)
✓ Folders: data /home/you/.local/share/enzo · settings /home/you/.config/enzo
✓ Credential vault: encrypted file, key in vault.key (less safe than a keychain)
✓ Database: bundled Postgres 16 · pgvector 0.8.7, Enzo's portable build (runs on any processor)
✓ Search by meaning: all-MiniLM-L6-v2, on this computer (nothing is sent anywhere), in /home/you/.local/share/enzo/models
✓ Gateway: running 0.4.0 at http://127.0.0.1:8787 · accounts: none yet (/login chatgpt in the app)
✓ Log: /home/you/.local/state/enzo/logs/gateway.log (`enzo logs` shows it; attach it to a bug report)
· Always on: not set up (`enzo service install` keeps Enzo on while this computer is awake; `enzo deploy user@host` on one that never sleeps)
· Desktop apps: no screen here (a server): Enzo uses apps only on a desktop
```

On a Mac, the vault line should say `system keychain`, and the desktop lines check Screen Recording
and Accessibility (from the code; not run on a Mac for this guide).

## 6. Optional: keep Enzo on

By default Enzo runs while you use it. When you close the apps, it keeps going only while a
reminder or scheduled task is due, then stops itself. That suits most people.

To keep Enzo on all the time on this computer, so scheduled work and watches never wait for you to
open it:

```bash
enzo service install    # a LaunchAgent on macOS, a systemd user service on Linux
enzo service status     # is it running, and does it start at login
enzo service stop       # off until you start it again
enzo service start
enzo service remove     # take it out (your data stays; --delete-data deletes it)
```

It still sleeps when your computer sleeps. On a Mac, the test session measured it using about the
same memory as the plain install (about 490 MB idle), and launchd brought it back about 5 seconds
after it was killed ([issue #129](https://github.com/Atishay8192261/Enzo/issues/129)).

For a machine that never sleeps, `enzo deploy me@myserver` runs the same private Enzo on a server
you own and reaches it over SSH: [Always on](ops/deploy.md). That path is still being tested.

## Everyday commands

| Command | What it does |
| --- | --- |
| `enzo` | Open the terminal app (a new chat) |
| `enzo -c` | Go back to your last chat |
| `enzo web` | Open Enzo in your browser |
| `enzo setup` | Run the guided setup again |
| `enzo ask "…"` | Ask once from a shell and print the reply ([options](adr/0075-scriptable-ask.md)) |
| `enzo doctor` | Check the install |
| `enzo logs` | Show Enzo's log (`-f` keeps following it) |
| `enzo backup` | Save chats, memories, files and settings into one file in `~/Enzo-backups` ([backup](ops/backup.md)) |
| `enzo update` | Update to the newest release |
| `enzo stop` | Stop Enzo until you open it or restart the computer (reminders and scheduled work stop too) |
| `enzo service remove` | Turn off staying on: Enzo then runs only while it is open. `enzo service install` turns it on again |

`enzo --help` lists the rest.

## Where Enzo keeps things

| Folder | What is in it |
| --- | --- |
| `~/Enzo` | Files you and Enzo work on, `Memory.md`, `Goals.md`, `People.md` |
| `~/.local/share/enzo` | The database, the terminal app, the search model |
| `~/.config/enzo` | Settings, your playbooks, and the encrypted vault file where there is no keychain |
| `~/.local/state/enzo` | The running gateway's log |

The same paths are used on macOS. Your chats and memories stay on your computer. Enzo sends what a
task needs to the model, search and accounts you connected. More in [Privacy](privacy.md).

## Remove Enzo

Sign out of your accounts first (`/logout <provider>`, or **Settings → Accounts** on the web). On a
Mac, and on a Linux desktop with a keychain, keys and sign-ins are in the system keychain, and
deleting folders leaves them there.

```bash
enzo service remove
enzo stop
uv tool uninstall enzo-agent
rm -rf ~/.local/share/enzo ~/.local/state/enzo ~/.config/enzo
```

`~/Enzo` holds your own files, so it is left for you to delete or keep. uv also keeps the packages
it downloaded (about 750 MB after one install): `uv cache clean` empties that, for everything you use uv for. API keys you made stay valid
at the provider until you delete them there.

## What this guide was checked on

Run on Dec 23, 2026, on a clean Linux x64 machine as a normal user, with Enzo 0.4.0, then the
install and update steps again with 0.4.1 once it was released:

- **Tested:** the curl install, `enzo --version`, `enzo doctor` before and after the first start, the
  first `enzo` (terminal app download and the setup screen above), `enzo web` starting, `enzo ask`
  with no account, `enzo logs`, `enzo backup`, `enzo update`, `enzo stop`, running the installer
  again (it moved 0.4.0 to 0.4.1), `enzo service status`, and the remove steps.
- **Not tested in this pass:** `enzo service install` (this machine has no systemd user session; on
  the Mac it was run by the test session, issue #129), `enzo deploy`, macOS, Sign in with ChatGPT, real API keys, Google, GitHub, the web
  first run in a browser (the picture above is from the web app's own screenshot checks), and
  `uv tool install enzo-agent`.
