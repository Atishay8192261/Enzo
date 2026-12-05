# ADR 0058 — Requests from other websites are refused

- **Status:** Accepted (2026-12-05, Atishay: "check that rejects requests from other websites": yes).
- **Spec:** §12.2 (the user is the only principal; everyone else is a third party), §12.3 (nothing bypasses the gate).
- **Builds on:** ADR 0006 (gateway), ADR 0016 (local host names only: the DNS-rebinding defence).

## Context

The gateway listens on `127.0.0.1` and has no token yet (phone access waits for one). Any page the user visits can
make their browser send a request there. The host check (ADR 0016) stops a page that rebinds its own domain, but not
a page that simply posts to `http://127.0.0.1:8787`. JSON routes already refuse the bodies a page can send without
asking first (a 422), and the voice route refuses CORS-simple types (ADR 0052), but a route without a body needs
nothing: stop a turn, stop a helper, check or cancel something, delete a chat.

## Decisions

1. **One ASGI middleware (`enzo.gateway.origin.SameSiteOnly`) refuses POST, PUT, PATCH and DELETE** from another
   website with a 403 ("refused: this request came from another website") before any route runs.
2. **"Another website":** `Sec-Fetch-Site: cross-site`, or an `Origin` whose host is not one of the gateway's own host
   names (`allowed_hosts`: `127.0.0.1`, `localhost`, `::1`). `Origin: null` (a sandboxed frame, a `file:` page) has no
   host and is refused. The port does not matter: the web app in development is served by Vite on another port and
   proxies to the gateway with the browser's `Origin`.
3. **No `Origin` passes.** The terminal app, the SDK in Bun or Node, `curl` and `enzo` commands are not web pages, and
   browsers send `Origin` on every POST/PUT/PATCH/DELETE they make for a page.
4. **GET stays open.** Sign-in callbacks are pages a provider sends the browser to, and every GET only reads; reading
   across sites is already blocked by the browser (no CORS headers).
5. **It runs in every mode, tests included** (the host check skips tests because the test client's host is
   `testserver`), so every gateway test goes through it.

## Consequences

- A page on any other site can no longer change anything in Enzo through the user's browser.
- Reaching Enzo from a phone (Tailscale) or another name means adding that host to `allowed_hosts`, which this check
  and the host check share; that comes with the gateway token.
- Verified: `tests/gateway/test_origin.py` (mutations of each rule are caught); live, a real gateway refused
  `Origin: https://evil.example` and `Sec-Fetch-Site: cross-site` with 403 while the web app (Vite, Chromium) created
  a chat and sent a message; a page served from `127.0.0.2` posting to the gateway from Chromium got 403s.
