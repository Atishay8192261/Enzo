# ADR 0116 — A connector that was out of reach comes back by itself

- **Status:** Accepted (2026-12-23), from the connector test runs Atishay asked for the same day.
- **Spec:** §8.2 (status in plain words), §8.3 (failures). Builds on ADR 0012, 0026, 0062, 0098.

## Context

Enzo lists a connector's tools when it starts, when it is added, and on a check. If nobody answered at that moment, the
connector had no tools until the person pressed Check. A laptop opened before its network is up lost Notion, GitHub,
Gmail, Calendar and Drive for the day. Asked for GitHub, the model even said "GitHub is not connected: run /login
github", which was not true.

## Decision

1. **Trying again.** A listing that failed because nobody answered, or because the server is in trouble (no connection,
   a timeout, HTTP 5xx or 408, a web page instead of an answer), is tried again after 30 seconds, then 1, 2, 5 and 15
   minutes, then every 15 minutes. A check, a remove or a disconnect replaces the waiting try.
2. **Never after a refusal.** A rejected sign-in or key, or any other 4xx, waits for the person. A service that asked
   Enzo to slow down (429) gets its 15 minute pause first (§8.3).
3. **Only the listing.** A call that failed is never repeated (§8.3): the model or the person decides.
4. **The reason is said.** The app shows why and "Enzo keeps trying by itself". Asked for such a connector's tools, the
   model hears that it does not work right now, not that there is no such connector. The service's own words stay out
   of what the model hears here, because this text is not fenced (§12.4).
5. **A sign-in goes on when the browser stops waiting.** If the service is slow to exchange the code, the page says
   "Still finishing" and the attempt goes on. The tokens are kept before the attempt says "connected".
6. **One add at a time per name.** Two windows adding the same connector no longer share, or delete, each other's
   tokens.

## Consequences

- While something is out of reach, Enzo sends it one small request every 15 minutes.
- Not covered: a connector that worked when Enzo started and is down later keeps its tools, and each call says so.
