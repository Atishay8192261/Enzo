# ADR 0134 — Enzo stays on in the background, from its first start

- **Status:** Accepted for the build (2026-12-30), after a review from a new user's side. Real AI and a real restart on
  Atishay's Mac: owed.
- **Spec:** §9.2 (persistent runtime), §9.3. Changes ADR 0021 (5, 7) and ADR 0034 (who gets the service).

## Context

Two things a user meets in the first week, both seen on 0.4.1 and on main:

- **A reminder is lost by a restart.** ADR 0021 kept the gateway on after the last window closed, but nothing started it
  after a restart. The reminder came when the user next opened Enzo, and nothing had told them so.
- **`enzo web` lived in its terminal.** Closing that window ended Enzo under the open page, and the page said nothing.

ADR 0034 already had the answer, a service that starts with the computer and comes back after a crash, but only for those
who found `enzo service install`.

## Decision

1. **On by default.** The first `enzo` or `enzo web` installs the service of ADR 0034 for the user (systemd user unit,
   launchd agent). Every app then only connects to it: closing a window or a terminal stops nothing.
2. **Said once, off in one step.** One line as the first app closes. Off: Settings, About Enzo on the web, or
   `enzo service remove`. Off stays off, after an update too. Then Enzo works as before.
3. **One Enzo.** It takes over from a running gateway only when no app is open and nothing runs, under the launcher's
   lock. A service that finds its port answered ends. No service of its own where the user's Enzo is on another machine
   (`enzo deploy`), in a clone, or where `ENZO_…` settings or moved XDG folders say that they run it their own way.
4. **No system setting is changed unasked.** On Linux it runs while the user is logged in; `enzo service install` also
   asks for lingering, as before. On a Mac an agent only ever runs after the login that unlocks the keychain, so accounts
   stay there and no vault file is made.
5. **It never gets in the way.** Where it can't be set up (no systemd, a failed start), it is undone, written to the log,
   and Enzo works the old way. The next version tries again.
6. **An update moves it on.** `enzo update` restarts it when nothing runs, otherwise the next app that opens does. An
   update from an app restarts it in place, as before.
7. **What it takes from the terminal** (PATH without a project's folders, proxies, language) is kept in Enzo's own 0600
   record, not in the unit.
8. **An open page says when Enzo does not answer**, within seconds, and what to do.

### The Mac app

macOS gives Screen Recording and Accessibility to the program that started a process. Under launchd that is a bare
`python3.13`: an update replaces it, and macOS 26 does not list a bare program under Screen Recording at all. So launchd
starts a small app, Enzo.app, and the app starts Enzo. Measured: the switches then say "Enzo", and hold after an update.

- **It starts one thing:** `python -I -m enzo.cli serve --service`, through a link in `~/.local/share/enzo`. It reads no
  argument, no variable and no file, and gives Enzo a fresh environment.
- **No code gets in:** hardened runtime and library validation, with a free local signature. Hardened runtime alone was
  not enough where System Integrity Protection is off; library validation is. No Apple account is needed.
- **Built once and kept.** The switches are tied to its exact bytes, so the built app is in the package, a test holds
  its hash, and it is put in place only where it is missing or damaged. No user needs a compiler.
- **No window, no Dock icon, no menu.** Its name and icon show in System Settings only.
- **Missing or off, Enzo still stays on.** Without the app launchd starts Enzo itself.
- **The switches are asked for when a task needs them**, not at install. The right page opens by itself and the task waits
  up to two minutes. Accessibility is needed. Without Screen Recording the task goes on with the windows' text.
- **About once a month macOS asks again for Screen Recording** (15 and later; no app can turn that off). A picture that does
  not come in 8 seconds, or a no, is said in the step, and the task goes on. A scheduled task never waits for that question.
- **From 0.4.1:** the switches of the terminal no longer count. The first task opens the page and says to turn on Enzo, not
  the terminal. Nothing else asks.

## What stays open

- **A program that can already change Enzo's own files** (its environment, or the link) can use Enzo's switches. The same
  holds for any app whose code a user's own programs can write; without a paid signature and a sealed Python it can't be
  closed. Before, every program started from the terminal had the terminal's switches.
- Folder questions (Desktop, Documents, Downloads) come once more, now for Enzo.
- Deleting the app by hand keeps Enzo off after a restart until it is opened once, which mends it.
- A computer that is off or asleep delivers late, marked late, as before.

## Rejected

- **A login item, or a window that stays open:** more to see and to manage, and it dies with a crash.
- **Starting the user's Python without an app:** no lasting switch, see above.
- **A paid Apple signature:** a yearly cost and an account for what a local one does here.
