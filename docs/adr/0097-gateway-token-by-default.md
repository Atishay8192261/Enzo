# ADR 0097 — A gateway token by default

- **Status:** Accepted (2026-12-17). Picked by Atishay 2026-12-17 ("Yes, token by default"), from the spec audit.
- **Spec:** §11 (security), §11.2 (approvals are the user's).
- **Builds on:** ADR 0006 #6 (a token only in production), ADR 0049 (approval cards), the same-site check
  (`gateway/origin.py`).
- **Changes:** ADR 0006 #6: an installed Enzo now always has a token.

## Context

The spec audit found that an installed Enzo's gateway asks for no token. `Settings.api_token` is required only when
`ENZO_ENV=prod`, and `authorized()` lets every request through when it is unset. The same-site check refuses web
pages, but it lets through any request with no `Origin` header, because that is how the terminal app looks. So any
program on the computer can drive Enzo on `127.0.0.1`. That includes a command Enzo itself runs (a test script, a
package's install step), which could list the open approval cards and answer its own. The same holds for the
always-on machine's SSH forward.

## Decisions

1. **One token per installation.** The first time an installed gateway starts with no `ENZO_API_TOKEN`, it makes a
   random token (`secrets.token_urlsafe(32)`) and writes it to `gateway-token` in Enzo's state folder, readable only by
   the user (`write_private`). Later starts read it. `ENZO_API_TOKEN` still wins when it is set. This applies to
   `serve_gateway` (the gateway the apps start, `enzo serve` and `enzo service`). A developer's `enzo-server` and the
   tests are unchanged: they have a token only when one is set.
2. **Enzo's own programs send it.** The launcher's checks, `enzo doctor`, `enzo ask` and the other commands read the
   token from the same place, and still send it only to a listener that is the user's own (`listener_is_mine`). The
   terminal app gets it as `ENZO_API_TOKEN` when `enzo` starts it. Commands Enzo runs never get it: their environment
   is an allowlist (`tools/shell.py` `PASSED_ENV`).
3. **`enzo token` prints it**, for the user's own scripts:
   `curl -H "Authorization: Bearer $(enzo token)" http://127.0.0.1:8787/brains`.
4. **The web app signs in with a one-time code.** A page cannot be trusted with the token in its HTML: any program can
   fetch that HTML. Instead:
   - `enzo web` asks the gateway for a code (`POST /auth/web-code`, with the token). The code works once, within
     60 seconds.
   - It opens the browser at `/auth/web?code=…`. The gateway checks the code, sets the cookie `enzo_token` (the token, until decision 7;
     `HttpOnly`, `SameSite=Strict`, `Path=/`, kept 400 days, the most browsers allow, so an installed web app opens
     signed in), and sends the browser to `/`.
   - From then on the browser sends the cookie on every request. The access log already hides the query of `/auth/`
     routes (`RedactAuthQuery`).
   - Without the cookie, the web app shows one screen: "Open Enzo from your terminal: `enzo web`".
   - The same-site check still runs, so a page on another site can neither send the cookie (`SameSite=Strict`) nor make
     changes.
5. **The always-on machine.** Its service makes its own token (decision 1). Before the SSH forward is used, `enzo` runs
   `enzo token` there over the same SSH connection and uses the answer as in decision 2. Nothing is copied to disk on
   the laptop.
6. **What the gateway accepts.** `authorized()` accepts `Authorization: Bearer <token>` or the `enzo_token` cookie, both
   compared in constant time (the cookie is a session since decision 7). `/healthz` and the `/auth/` sign-in pages stay open.

7. **The cookie holds a session, not the token** (security review M9, 2026-12-18). Browsers send cookies for
   `127.0.0.1` to every port on it, so anything else listening there got the token itself, for 400 days. Now:
   - `/auth/web` sets `enzo_session`: a new random secret (`secrets.token_urlsafe(32)`), `HttpOnly`,
     `SameSite=Strict`, `Path=/`, kept 30 days. It also deletes the old `enzo_token` cookie.
   - Since #434 the name carries the gateway's port, `enzo_session_8787`: with one name, two Enzos on one computer
     replaced each other's cookie and signed the browser out. A cookie under the bare name still opens the Enzo whose
     session it holds, which moves it to the new name; any other Enzo leaves it alone.
   - The gateway keeps only an HMAC of each secret, keyed with the token, in `web-sessions.json` in the state folder
     (0600, `write_private`). A new token ends every session. A missing or unreadable file lets nobody in.
   - A session ends after 30 days without use. A use past half its life starts it again and sends the cookie again.
     At most 20 browsers are signed in at once; the one that would end first goes.
   - `POST /auth/sign-out` ends this browser's session. `DELETE /auth/web-sessions` (with the token) ends them all.
   - `GET /auth/web-sessions` lists the signed-in browsers: a random id, the browser and system from a short fixed list
     (never the raw user agent), when it started and when it was last seen (written at most every 10 minutes), and
     which one is asking. No address is kept. `DELETE /auth/web-sessions/{id}` ends one; ending this browser's own
     signs it out. `DELETE /auth/web-sessions?keep_this=true` ends every browser but this one. Files written before
     the list (only end times) still load: those browsers show as unknown.
   - `authorized()` accepts the bearer token or a live session. The token sent as a cookie no longer opens anything,
     so a browser signed in by an older Enzo shows "Open Enzo from your terminal: `enzo web`" once.
   - Still true: a program on another local port can get the session cookie if the browser visits it. The session
     opens what the web app can do, but it ends on its own and can be ended, and the token stays with Enzo's
     programs.

8. **Sign-in links answer only the user's own programs** (security review M11, 2026-12-18). Opening a link puts it on
   a command line (`xdg-open URL`, then the browser's), and on Linux every user can read command lines. So another
   user could copy the one-time web code, or a Google/ChatGPT/connector sign-in link, and use it first: sign their
   own browser in, or finish a sign-in with their own account so Enzo reads their mail as the user's. Now, on Linux,
   a request to `/auth/…` (or `/api/auth/…`) that comes over loopback must come from a TCP socket owned by the user
   the gateway runs as, or by root; the kernel names each socket's owner in `/proc/net/tcp` (`gateway/same_user.py`,
   `SameUserSignIns`). Others get 403. Requests from other computers, and other systems, are unchanged. A proxy run
   as another user (not root) in front of the gateway can no longer reach the sign-in pages.

## Limits

A program running as the same user can still read `gateway-token`, like it can read the user's other files. The token
stops programs that do not know where it is or do not look, every other user on the computer, and pages in the browser.
It does not sandbox the commands Enzo runs. That needs an operating-system sandbox, which is a separate decision.

## How to verify

1. Start Enzo (`enzo`). `curl http://127.0.0.1:8787/brains` answers 401.
   `curl -H "Authorization: Bearer $(enzo token)" http://127.0.0.1:8787/brains` answers 200.
2. `ls -l` on the token file shows `-rw-------`.
3. `enzo web` opens the web app signed in. Opening `http://127.0.0.1:8787` in a private window shows the "Open Enzo
   from your terminal" screen. Opening the same `/auth/web?code=…` link twice fails the second time.
4. `enzo doctor` and `enzo ask "hi"` work as before.
5. In a chat, ask Enzo to run `env`: the output has no `ENZO_API_TOKEN`.
