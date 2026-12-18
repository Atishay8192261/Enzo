# ADR 0103 — A hosted demo: one private Enzo per invited visitor

- **Status:** Accepted for the build (2026-12-18), Claude, at Atishay's request. He wants recruiters and hiring
  managers to try Enzo with one link or one command, for "a few users at least", and chose "Both": a hosted demo
  and the one-line install.
- **Amends:** the decision of 2026-11-18 ("No Enzo-run servers… A hosted service for everyone is not planned"). That
  still holds for everyone: this is a small demo by invite, on a machine Atishay runs, with his model key. Enzo
  itself stays single-user; the demo runs one whole Enzo per visitor.
- **Builds on:** ADR 0034 (`enzo serve --service`, the vault key file), 0097 (the gateway token), 0048 (guided setup),
  0040 (toolboxes), 0045 (media spending).
- **Spec:** §11.2 (secrets only in a vault), §12. No spec change.
- **How to run it:** `docs/ops/demo.md`.

## Context

A recruiter will not make a model account or wait for a 1 GB install to look at a portfolio project. Enzo is built
for one person on their own computer: one database, one workspace, the user's own accounts, tools that run commands
and drive the browser and desktop. Sharing one Enzo between visitors would mix their chats and memory.

## Decision

1. **One whole Enzo per invite.** `enzo demo invite NAME` makes an invite: a random link token (24 bytes) and a
   folder `visitors/NAME/` with that visitor's own data (bundled Postgres), state, settings, workspace and port on
   127.0.0.1. Setup is marked done and the vault gets its own key file. Visitors share nothing but the search model's
   files (read-only use, one copy).
2. **One front door.** `enzo demo serve` (`enzo.demo.door`) is the only process that listens for visitors, on
   127.0.0.1:8800; Tailscale Funnel publishes it over HTTPS (free on every Tailscale plan). `/i/<token>` sets an
   `HttpOnly`, `Secure`, `SameSite=Lax` cookie for 30 days and opens `/`. Every other request needs a valid invite
   cookie; it goes to that visitor's Enzo with its gateway token added, its cookies, `Origin` and `Referer` left
   out, the path and query passed exactly and the answer streamed back (chat events included). A change sent by a
   page on another site is refused at the door, as the gateway does for itself (`SameSiteOnly`). A request with no
   invite reaches no Enzo. The door keeps no access log, since an invite link's path is the visitor's key.
3. **Started on first use, removed with the invite.** A visitor's Enzo starts on their first request (the door
   shows "Starting your own Enzo" and reloads; a few seconds). `enzo demo revoke NAME` only removes the invite; the
   door stops that Enzo within 30 seconds and deletes its folder. Only the door starts, stops and deletes visitors'
   Enzos.
4. **The demo's key, nothing else of the machine.** A visitor's Enzo gets `ANTHROPIC_API_KEY` / `OPENAI_API_KEY`
   from the door's environment with `ENZO_USE_ENV_KEYS=1`, plus `PATH`, locale, certificates and proxy settings.
   No other variable of the machine reaches it (no `ENZO_*` setting, no token, no cloud credential).
5. **A demo Enzo keeps to its own folders** (`ENZO_DEMO=1`, `enzo.gateway.demo`): the `browser`, `computer`, `code`
   and `media` toolboxes and `run_command` are not registered, and changes to connections, connectors, logins, note
   folders, code projects, updates, phone pings, voice notes, media limits and anything that opens a file on the
   machine answer 403 "Not available in the demo" with the install link. A watch never reads a page on the
   machine or its network, even one the visitor approves (`Sources(local_ok=False)`): the machine is not theirs,
   and its cloud metadata address holds its own secrets. Chat, memory, files in its own workspace,
   documents, reminders, schedules, goals and web search and reading stay.
6. **Spending is capped at the provider.** The demo key gets a monthly limit in the provider's console (Anthropic
   workspace or OpenAI project spend limit). Enzo adds no meter of its own for this.

## Left out

- Sign-in with Google or GitHub in the demo: Google's unverified app shows a warning and expires grants after 7 days,
  and a visitor's mail has no place on Atishay's machine.
- Stopping idle visitors' Enzos, and a nightly reset: for a few visitors (about 400 MB of memory each) on a 12 GB
  free VM it is not needed; revoke resets one.
- A sandbox stronger than separate processes and folders under one user account. The tools that could reach outside
  a visitor's folders are gone (decision 5) and web reads already refuse private addresses; containers would be the
  next step if the demo ever grows past a few invites.

## How to verify

1. `ENZO_DEMO=1` gateway: `POST /api/connectors` answers 403 with the install link; `POST /api/conversations` works;
   the tool list has no `run_command` and no browser, computer, code or media toolbox (`tests/gateway/test_demo.py`).
2. `enzo demo invite ada`, `enzo demo serve`: `/` without the link is 403; the link answers 303 with the cookie;
   `/api/healthz` answers 200 within seconds; `/api/connections` shows the model account "environment"; a POST with
   `Origin: https://evil.example` is 403 (`tests/demo`).
3. `enzo demo revoke ada`: within 30 seconds the door logs `demo.stop` and `demo.deleted` and the cookie gets 403.
