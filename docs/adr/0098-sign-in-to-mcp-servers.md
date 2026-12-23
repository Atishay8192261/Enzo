# ADR 0098 — Sign in to an MCP server instead of pasting a key

- **Status:** Accepted (2026-12-17). Atishay asked that every connector use plain sign-in (OAuth) wherever the service
  allows it, so users need no API keys.
- **Spec:** §8 (connectors), §11 (secrets stay in the vault).
- **Builds on:** ADR 0062 (MCP servers the user adds), ADR 0026 (Google sign-in: attempt, callback, `/auth/` pages),
  ADR 0009 (the vault).

## Context

A user's own MCP server (ADR 0062) takes an optional key, pasted by hand. The MCP specification's authorization part
lets a remote server ask for OAuth 2.1 sign-in instead:

1. The server answers `401` and names its protected-resource metadata (RFC 9728).
2. That metadata names an authorization server, whose metadata (RFC 8414) gives its endpoints.
3. The client registers itself (dynamic client registration, RFC 7591) or uses a client id metadata document.
4. The user signs in with PKCE, and the token is bound to the server (`resource`, RFC 8707).

More and more hosted MCP servers work only this way. The `mcp` SDK Enzo already uses (2.3) does all of it in
`mcp.client.auth.OAuthClientProvider`, an `httpx2.Auth`. Enzo has to supply where tokens are kept, what to do with the
sign-in link, and how the code comes back.

## Decisions

1. **A URL server can use sign-in in place of a key.** `ServerSpec` gets `sign_in: bool` (URL only; not with a key or
   a header). Terminal: `/connectors add <name> <url> --sign-in`. Web: a "Sign in" choice next to "Key". When a
   server without either answers `401` and publishes OAuth metadata, the preview's error says: "This server asks you
   to sign in: add it again with Sign in".
2. **Signing in is an attempt, like Google's.**
   - `POST /connectors/sign-in` with the spec starts an attempt (an id; it expires after 10 minutes). In the
     background it runs the SDK's provider and lists the tools through it.
   - The provider's `redirect_handler` records the authorization URL (and its `state`). The route returns
     `{login_id, url}`, where `url` is `http://127.0.0.1:<port>/auth/mcp/<login_id>` and redirects to that
     authorization URL.
   - The redirect URI is `http://127.0.0.1:<port>/auth/mcp/callback`. The callback finds the attempt by `state`, hands
     the code to the provider's `callback_handler`, and shows the same "Signed in to Enzo" page as Google.
   - `GET /connectors/sign-in/{login_id}` gives `pending`, `failed` (with words), or `connected` with the tool
     preview. The user confirms the reads as today, and `POST /connectors` with `login_id` saves the server.
   - The access log already hides `/auth/` queries.
3. **Registration.**
   - Enzo registers itself with dynamic client registration: `client_name` "Enzo", that redirect URI, grant types
     `authorization_code` and `refresh_token`, and `token_endpoint_auth_method` "none" (a public client with PKCE).
   - A server with no registration endpoint gets the answer: "This server needs a client registered by hand; use a key
     for now". Client id metadata documents need a public HTTPS page for Enzo and are left for later.
4. **Tokens live in the vault.** The tokens and the registered client are kept as one JSON entry, `connector:<name>`,
   the same entry a key uses. The saved spec records `sign_in: true` instead of `has_key`. A `TokenStorage` reads and
   writes that entry, so a refreshed token is saved as soon as the provider gets it. Removing the server deletes the
   entry, as today.
5. **When the sign-in runs out.** In use, the provider refreshes tokens by itself. When it would need the user again
   (the refresh is refused), the connector stops like a rejected key does today. Its words are "sign in again:
   `/connectors check <name>`", and `check` on a sign-in server starts a new attempt instead of reconnecting.
   Background work never opens a browser.
   **Only a refusal ends it (corrected 2026-12-23).** The SDK keeps neither when an access token runs out nor what the
   service said about itself, and it forgets the tokens whenever a refresh fails. So every sign-in ended at its first
   expiry, and an outage ended one too. Now the vault entry also holds the expiry and the service's OAuth metadata
   (nothing secret). A refresh that meets an outage (5xx, 408, 429, or a page instead of an answer) fails that request
   only. All connectors of one saved server share one sign-in, because a refresh token works once.
6. **Nothing else changes.** Tools, approvals, fencing, read-only rules and the installation pin (ADR 0062) work the
   same with a signed-in server.

7. **One click means one click (added 2026-12-23).** Atishay: "for all the connectors we need to have one click sign
   in". The web app opens the sign-in page in a new tab, made inside the click so the browser allows it, and cut off
   from Enzo's page (`opener = null`). The link to copy stays for a browser that opens no tab, or opens it inside
   another app. In the terminal a popular service needs only its name: `/connectors add notion`. The list is one JSON
   file, shared by both apps and by `scripts/check_sign_ins.py`, which tries every address without an account.

## Not done

- Client id metadata documents (decision 3), a client registered by hand, and sign-in for stdio servers (the MCP
  specification uses environment credentials for those).
- Moving Enzo's own GitHub and Google sign-ins onto this code. They predate it and work.

## How to verify

1. With a test OAuth MCP server (the `mcp` SDK's example auth server, or a hosted one such as Linear's):
   `/connectors add linear https://mcp.linear.app/mcp --sign-in` opens the browser. Signing in shows the tools, and
   confirming saves the server.
2. `mcp-servers.json` holds no token. The vault entry `connector:linear` holds it.
3. Restart Enzo. The tools work without signing in again.
4. Revoke Enzo's access at the provider. The next use stops the connector with "sign in again", and
   `/connectors check linear` signs in again.
