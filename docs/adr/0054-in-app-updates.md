# ADR 0054 — Updates from inside the apps

- **Status:** Accepted (2026-12-05).
- **Request from Atishay (2026-12-04):** a new release shows as a banner at the top of the web and terminal apps, and one
  click installs it. No command to run.
- **Builds on:** ADR 0016 (one-line install, `uv tool`, the launcher), ADR 0034 (always-on Enzo).

## Context

`enzo update` already ran `uv tool upgrade enzo-agent`. Nobody runs it unprompted. The gateway imports modules lazily,
so once new code is on disk a running gateway must restart straight away, or old and new modules mix.

## Decisions

1. **The gateway checks, the apps show.** `GET /update` asks PyPI's JSON API for `enzo-agent` (the index `enzo update`
   installs from). It asks at most every 12 hours and only when an app asks, so a closed Enzo never calls out. The
   answer is kept in `update.json` in the settings folder; a failed check is not kept. Pre-releases never count.
   `ENZO_UPDATE_CHECK=off` turns checks off (tests set it); `ENZO_UPDATE_URL` points at a stand-in index.
2. **One click installs exactly what was shown.** `POST /update {version}` takes JSON only, so a web page cannot send
   it unasked (CORS-simple bodies are refused). It refuses (409):
   - a version other than the newest;
   - while any turn runs (`ConversationService.working()`) or any background work does (`Runner.busy()`:
     scheduled tasks, helpers, workflows, the daily brief, watches, a Telegram message being handled), since a
     restart would cut it. A paired Telegram bot keeps a background gateway on (`Runner.add(..., stays_on=…)`), but
     an idle bot is not work and never holds an update;
   - while another update is running;
   - where the apps can't install.

   It installs exactly that version (`uv tool upgrade enzo-agent==X`): a release published after the banner was
   drawn is never installed unseen. uv keeps the tool's own requirement unpinned, so the next `enzo update` still
   moves on. A failed install answers 502 with the last lines of uv's output and keeps running. The restart waits
   until nothing runs, including work that started during the install.
3. **Where the apps can't install, they say how.**
   - An always-on machine (`enzo serve --service`): `enzo update`, then `enzo deploy update`, on the user's computer
     (`enzo deploy update` installs the computer's own version there).
   - A Mac running Enzo under Rosetta: `enzo update` once, which moves it to the Mac's own Python (#84); the apps
     never install there.
   - A copy not installed by the install script (a clone; no `uv tool` environment): the install command.
   - A gateway with no restart hook (`enzo-server` by hand): `enzo update`.
4. **The gateway restarts itself in the same process.** After answering, it stops serving, runs the exit hooks except
   the one that removes its pid file, then `os.execv`s `python -m enzo.cli` with its own arguments. The launcher keeps
   tracking it by pid, and another app starting meanwhile waits instead of starting a second gateway on the same
   database. The bundled Postgres goes through pgserver's normal stop-and-start.
5. **A stop never waits on an open stream.** uvicorn waited for every connection to close, and an app's `/events`
   stream never does. The launcher then killed the gateway after 20 s, skipping the exit hooks. Now
   `timeout_graceful_shutdown=5` (measured: stopped in 6.3 s; before, still running at 30 s).
6. **Dead users of the bundled Postgres are forgotten.** pgserver stops Postgres when the last process listed in
   `.handle_pids.json` exits. A killed or crashed gateway never takes its pid out, so Postgres ran on forever after.
   `bundled_db.forget_dead_users` drops gone pids at each start, under pgserver's lock.
7. **The web app** shows a bar above the top bar: "Enzo X is out (you have Y)", What's new (the release page), Update
   now, Later. Later is remembered per release in the browser. After Update now it polls `/healthz` until the gateway
   reports the new version, then reloads, which serves the new web app. Just before the reload it keeps the tab's chat
   and unsent words in `sessionStorage` (that tab only); the page after the reload opens that chat with the words back.
   Files attached but not sent are not kept: they would have to be uploaded again.
8. **The terminal app** shows one line at the top: "↑ Enzo X is out (you have Y) · click or /update to install".
   - `/update` installs, waits for the new gateway, then exits with code 75.
   - The launcher (`enzo`) then `execv`s `enzo -c`. It is the same pid, so it is still counted as an app. The new
     launcher fetches the new terminal app.
   - Before exiting, the app writes `restart.json` (settings folder, 0600): its own chat and the unsent words.
     `enzo -c` takes it once, if under 10 minutes old, and reopens that chat (not the last chat any window used)
     with the words back in the input. A fresh chat with nothing sent reopens fresh.
   - `/update later` hides the line until the next start, the restart line included.
   - When the gateway already runs a newer Enzo than the app (updated from the web app), the line says so and
     `/update` only restarts the app.

## Consequences

- An update from either app takes about 10 s here (uv install, Postgres stop and start, migrations).
- The check sends PyPI a plain request: no identifiers, no user data.
- Tested live (scratch install, `uv tool` from local wheels, a stand-in index):
  - web, with Playwright: 0.2.2 → 0.2.99, same gateway pid, page reloaded on the new code; no sideways scroll at
    390 px;
  - terminal, in a pty: 0.2.99 → 0.3.0, same launcher and gateway pids, the 0.3.0 terminal app reopened;
  - terminal, clicking the line with a chat open and words typed, while another window had moved the last-chat
    pointer: 0.4.0 → 0.4.1 reopened this window's chat with the words in the input;
  - bundled Postgres, through the API: 0.3.0 → 0.3.1 with an `/events` stream open, chat kept, back in 8 s.
- Still to try on a real Mac: the Rosetta case (`uv tool install --upgrade --python <arm64>`) and a real PyPI release.
