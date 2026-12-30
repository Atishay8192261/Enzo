# Troubleshooting

Find the message you see, then do what its line says. Start with `enzo doctor`: it checks the install
and names the fix for each problem (✗). Setup from the start: [Set up Enzo](setup.md).

Each fix below was run on a clean Linux x64 machine with Enzo 0.4.0 or 0.4.1, unless it says **not tested**.

## Installing

| You see | What to do |
| --- | --- |
| `run it without sudo: Enzo installs for you, in your home folder, and needs no root.` | Run the curl command again without `sudo`. |
| `Warning: you're root, so Enzo installs for root…` | It still installs. A normal user account is safer, because Enzo runs its tools and browser as that user. |
| `Open a new terminal (or run: export PATH="…/.local/bin:$PATH"), then start it with: enzo` | Open a new terminal, or run the `export` line it printed. The `enzo` command lives in `~/.local/bin`. |
| `enzo: command not found` right after installing | Same as above. |
| `Windows isn't supported yet. Install WSL, then run this inside it.` | Install WSL and run the curl command inside it. **Not tested.** |
| `error: Executable already exists: enzo (use --force to overwrite)` | A remove that stopped halfway left the `enzo` links behind. Run `uv tool uninstall enzo-agent`, then `rm -f ~/.local/bin/enzo ~/.local/bin/enzo-server`, then the curl command again. |
| `a download failed or did not match the SHA-256 this release pins (see above), so nothing was installed.` | A package changed on the way, or the network dropped. Nothing was installed. Try again later, on another network if it repeats. **Not tested.** |
| `uv's installer is not the one Enzo pins (its SHA-256 differs), so it was not run.` | The download changed on the way. Nothing was installed. Try again later, on another network if it repeats. **Not tested.** |

## Updating

| You see | What to do |
| --- | --- |
| On 0.4.0: `enzo update` prints `Nothing to upgrade`, a hint that `enzo-agent is pinned to 0.4.0`, then `Enzo 0.4.0 is already the latest.` | The 0.4.0 installer pinned that version for uv, so `enzo update` and the apps' Update button can't move past it. Run the curl install command again, once. Your chats and settings stay. From 0.4.1 on, `enzo update` installs the new version itself (in the code and its tests; not tried live yet, as there is no newer release). |
| `Enzo 0.4.0 is already the latest.` on a newer install | You have the newest release. |
| `Enzo 0.4.2 changes its database on this start: backed it up first to ~/Enzo-backups/before-updates/…` | Nothing to do. From 0.4.2 on, a new version copies the database before it changes it, and keeps the last two of these copies. Your own backups in `~/Enzo-backups` are never removed by this. |
| `… changes its database on this start and backs it up first, but … Nothing was changed.` | The copy could not be made (too little room, or the backup failed for the reason it names), so Enzo did not change the database or start. Free some space, then start Enzo again. |
| On 0.4.1: `Can't locate revision identified by '0043'` (or another number) | You went back to 0.4.1 after a newer Enzo changed the database, and 0.4.1 can't read it. Nothing was changed. Run the curl install command again to get the newest Enzo, and it opens your data as before. **Not tested on a Mac.** |
| `A newer Enzo changed this database, so Enzo … can't open it.` | The same, said plainly by 0.4.2 and later. Run the curl install command again. It names the copy made before the update, if there is one. |

## Starting

| You see | What to do |
| --- | --- |
| The first start takes minutes | Wait. It sets up the database and downloads the search model (83 MB) and a portable search extension. On the cloud test machine it took about 5 minutes (with `enzo serve`). Later starts are quick. |
| `Downloading Enzo's terminal app (134 MB, once per version)…` | Normal on the first `enzo` of each version. |
| `Port 8787 is used by another program, so Enzo can't start there. Close it, or choose another port with ENZO_PORT=8788.` | Close the other program, or start Enzo with another port: `ENZO_PORT=8788 enzo`. The ENZO_PORT part is **not tested**. |
| `What answers on port 8787 is not one of your programs, so Enzo won't use it.` | Another user's program is on that port. Use `ENZO_PORT=8788`. **Not tested.** |
| `✗ Your systemd user services aren't reachable here (Failed to connect to bus: No medium found). Log in once over SSH (not with su or sudo) and try again.` | Seen from `enzo service install` in a shell opened with `su`. Log in as that user directly (a desktop session or SSH), then run it again. That second part is **not tested**. |
| `enzo stop` says `Enzo is not running in the background.` though Enzo answers | You started it with `enzo serve`, which runs in the front. Stop it with Ctrl+C in its terminal. |

## `enzo doctor` lines

| Line | What to do |
| --- | --- |
| `✗ Credential vault: no secure place for credentials: this machine has no OS keychain.` | Seen on Linux before the first start. Start Enzo once (`enzo` or `enzo web`): with no keychain, Enzo makes an encrypted file vault and its key `vault.key` in `~/.config/enzo`, and the line turns into `✓ Credential vault: encrypted file, key in vault.key`. On a server, setting your own `ENZO_VAULT_KEY` is safer ([provider accounts](ops/provider-accounts.md#setup)). |
| `✗ Credential vault: this key can't open N saved credentials (…)` | Enzo is using a different vault key from the one those accounts were saved with. Use the same `ENZO_VAULT_KEY` or `vault.key`, or connect those accounts again. This line is new in 0.4.1. **Not tested.** |
| `· Search by meaning: the model (83 MB) downloads once when Enzo starts…` | Normal before the first start. Enzo finds things by their words until then. |
| `· Database: … Enzo puts its portable pgvector build in place when it starts…` | Normal before the first start. |
| `✗ Search by meaning: off, because Enzo runs on the Intel (x86_64) build of Python under Rosetta…` | On an Apple Silicon Mac, run `enzo update`. It moves Enzo to a native Python and keeps your data. **Not tested.** |
| `✗ Port 8787 is used by another program: close it or set ENZO_PORT.` | See Starting, above. |
| `✗ Connector <name>: … Fix it, then: /connectors check <name>` | One of your own connectors stopped working. Fix what the line says, then run the check it names in the app. **Not tested.** |
| `· Commands: no sandbox on this computer…` | Commands Enzo runs are normally kept to your Enzo folder and what they name (ADR 0118). An older Linux, or a container that blocks Landlock, can't do that: read each command on its card with that in mind. **Not tested.** |
| `· Desktop apps: no screen here (a server)…` | Normal on a server. Enzo uses desktop apps only where there is a screen. |

## Commands

| You see | What to do |
| --- | --- |
| `waits for a free place: number 2 in line` | As many commands run at once as this computer has processors (2 to 8), and two while it is low on memory. It starts by itself; Stop takes it out of the line. |
| `stopped: it used more than 4 GB of memory` | One command may use a quarter of this computer's memory. Ask for the work in smaller parts. |
| `stopped: it had nearly filled the disk` | Less than 1 GB was free and the command had taken it. Free some space and ask again. |
| `The sandbox kept the command from: <path>` | The command tried to use something its card did not list. Ask Enzo to run it again with that path in the command, if you want it to. |
| `The sandbox kept the command off the network.` | Ask Enzo to run it with internet access, or with access to programs on this computer (a local database). The card then says so. |
| A card that says `hidden files can hold passwords or keys` | The command wants to read a file that programs hide, because it holds settings and sometimes keys. Look at the path, and say yes only if you know what is in it. |
| A card that says `outside the sandbox` | The command does not work in the sandbox and can now reach your whole computer. Docker, Homebrew and `git push` with your SSH key to another place than GitHub need that. Approve it only if you would type it yourself. |

## Model accounts

| You see | What to do |
| --- | --- |
| `✗ I could not get an answer: no model account is connected.` | Run `enzo setup`, or `/login chatgpt` (or another provider) in the app. |
| OpenAI's page says "OpenAI has not verified this agent or its name." | Expected for an app each person runs on their own computer. Continue. **Not tested here.** |
| `Sign in again: /login chatgpt` | Your ChatGPT sign-in ended (30 days unused, or Enzo was disconnected in ChatGPT's settings). Sign in again. **Not tested.** |

More: [Provider accounts](ops/provider-accounts.md).

## Google and GitHub

Not tested in this pass: these come from the [Google setup](connectors/google.md) and
[GitHub setup](connectors/github.md) docs.

| You see | What to do |
| --- | --- |
| Google says "Google hasn't verified this app" | It's your own app, made in your own Google Cloud project. Click **Continue**. |
| Google signs you out every 7 days | Your Google app is still in Testing. In Google Cloud, open **Audience → Publish app**. |
| Google says an API is not enabled | Open the link in Google's message and enable it, then `/check google`. |
| The quick setup page isn't open to you (a work account) | Do it by hand: [Google setup](connectors/google.md#setup-by-hand-one-time-about-10-minutes). |
| GitHub tools say a permission is missing | Your fine-grained token lacks it. Make a new token with the permissions in [GitHub setup](connectors/github.md). |

## Scripts

| You see | What to do |
| --- | --- |
| `enzo ask "…"` waits and prints nothing inside a script or cron job | `enzo ask` adds piped input to the message, so it waits for input to end. Add `--no-stdin`, or give it `</dev/null`. |
| `enzo ask` exits with 3 | An action needs your yes. The card waits in Enzo: open the app to answer it. **Not tested.** |

## Still stuck

1. Run `enzo doctor` and copy its output.
2. Run `enzo logs -n 100` and copy the lines around the problem. The log never holds your messages or keys.
3. Open an issue at <https://github.com/Atishay8192261/Enzo/issues/new> with both, your OS, and what you did. In the
   web app, **Settings → About Enzo → Send feedback** opens the same thing with your version filled in.
