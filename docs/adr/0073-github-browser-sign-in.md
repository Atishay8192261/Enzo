# ADR 0073 — GitHub browser sign-in via OAuth App device flow

- **Status:** Accepted (2026-12-07). ADR 0113 adds Enzo's own GitHub App; the OAuth App here stays for people who
  set their own.
- **Spec:** §8.2 (auth flow, status check, setup doc), §8.3 (auth failures), §8.4 (revocation detection), §11.2 (secrets only in the vault).
- **Builds on:** ADR 0009 (credential vault), ADR 0012 (GitHub MCP connector), ADR 0026 (Google token renewal & revocation reporting), ADR 0058 (Origin check).
- **Setup and operations:** `docs/connectors/github.md`.

## Context

GitHub previously connected only through a fine-grained personal access token (PAT) pasted at `/login github`. Many users prefer signing in through GitHub in a browser instead of generating and pasting a PAT, while still wanting a local-first Enzo install with no Enzo-hosted server or embedded client secret.

GitHub OAuth Apps support the RFC 8628 device authorization flow (`POST https://github.com/login/device/code` and `POST https://github.com/login/oauth/access_token`) with a public `client_id`. GitHub supports expiring access tokens with rotating refresh tokens and will require expiration for newly registered apps starting January 5, 2027. Existing app settings can still allow a non-expiring token. [GitHub OAuth documentation](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/authorizing-oauth-apps#expiring-access-tokens)

## Decisions

1. **OAuth App device flow with `ENZO_GITHUB_CLIENT_ID` only:**
   - Enabled when `ENZO_GITHUB_CLIENT_ID` is set on the gateway (`Settings.github_client_id`).
   - No `client_secret` is configured or sent, and no third-party client ID (such as the GitHub CLI app ID) is bundled.
   - `GET /connections` advertises `"github"` alongside `"api_key"` (`["github", "api_key"]`) only when `ENZO_GITHUB_CLIENT_ID` is configured; otherwise it advertises `["api_key"]` only.

2. **Gateway API contract (protected by bearer auth and Origin check):**
   - `POST /connections/github/sign-in` (no request body) calls GitHub's device code endpoint with `client_id` and `scope="repo"`, and returns `{login_id, verification_url, user_code, interval, expires_in}` (seconds). `device_code` never leaves the server and is never logged.
   - The gateway continues polling while the browser is away. `POST /connections/github/sign-in/{login_id}` returns `{status: "pending" | "connected" | "failed", message: null | string}`. `DELETE /connections/github/sign-in/{login_id}` cancels a pending attempt and returns its final status. If sign-in already completed, it returns that result and keeps the account connected.
   - The server enforces GitHub's `interval`, increases cooldowns on `slow_down` (to the returned `interval` or `+5` seconds), enforces monotonic expiry (`expires_in`), sanitizes provider error codes, and keeps in-memory auth state bounded (`MAX_ATTEMPTS = 64`, pruning terminal/expired attempts).

3. **Why `scope="repo"` and why fine-grained PAT fallback stays:**
   - Classic OAuth Apps do not support fine-grained per-repository or per-permission grants; `repo` is the OAuth scope required for private repository reads and full hosted GitHub MCP + branch/release writes.
   - Users who want repository-by-repository selection or narrower permissions keep the fine-grained PAT path (`api_key` method) documented in `docs/connectors/github.md`.

4. **Identity validation, vault storage, and rotating tokens (`enzo.accounts.github`):**
   - Before saving credentials, Enzo validates the token against `GET https://api.github.com/user` and records `GitHubCredential` (`method="github"`, `label=<login>`) in the encrypted vault, leaving only non-secret metadata in `connections.json`.
   - Expiring tokens renew two minutes before `expires_at` via `POST https://github.com/login/oauth/access_token` with `client_id`, `grant_type=refresh_token`, and `refresh_token` (no `client_secret`).
   - Renewal is serialized across callers (`asyncio.Lock`) and across processes (`held(store.lock_path("github-renewal"))`) so rotating refresh tokens are never reused concurrently.
   - Permanent refresh rejections (including HTTP 200 `{"error": "bad_refresh_token"}`, `invalid_grant`, `refresh_token_expired`, or 401/403) disconnect `"github"`, clear the vault, and unmount GitHub tools; transient network/5xx failures preserve the stored credential.
   - An account check can renew or remove only the credential it actually tested. A check interrupted by an account replacement asks the user to check again.
   - The GitHub connector (`enzo.connectors.github`) resolves a fresh token per MCP HTTP request (`_Bearer` auth) and per REST call, never caching a past bearer indefinitely.

5. **Clean lifecycle across sign-out and PAT replacement:**
   - GitHub's OAuth token revocation REST endpoint requires `client_id:client_secret`, which device-flow installs intentionally do not hold. Local OAuth sign-out (`DELETE /connections/github`) removes local tokens, cancels pending/in-flight device-flow attempts via an epoch counter, holds renewal locks, and returns `remote_sign_out="not_confirmed"` with `remote_failure=null` so clients point the user to `https://github.com/settings/applications`.
   - Replacing OAuth with a PAT (`PUT /connections/github`) cancels pending OAuth attempts, signs out the prior OAuth entry, and stores the PAT cleanly. Stale in-flight polls from before sign-out or PAT replacement fail instead of reconnecting.

6. **A saved sign-in this Enzo cannot use says so (issue #233):**
   - A sign-in saved while `ENZO_GITHUB_CLIENT_ID` was set still shows as connected after Enzo restarts without it, but no token can be renewed, so no GitHub tools load. `GET /connections` now carries `problem` on that row: set the client ID and restart, or connect a token with `/login github token`. `/connections` in the terminal prints it under the row; `POST /connections/github/check` fails with the same words.
   - The connector hub records the reason on the tool registry (`ToolRegistry.unusable`, shared by every view). The `load_tools` catalog lists the toolbox as "cannot load now", and loading it returns the reason instead of "no toolbox called github". Loading the toolbox of a connector that is not connected at all says which `/login` command to run.
   - No network call is made to find this out: the hub skips the connector and reads the reason from the account. Disconnecting clears it.

## Consequences

- Browser sign-in works with any OAuth App configured with Device Flow enabled via `ENZO_GITHUB_CLIENT_ID`, without exposing any secret on the user's machine.
- Expiring and rotating tokens are supported natively without weakening token lifetimes.
- Remote revocation when signing out of OAuth requires visiting GitHub's Authorized OAuth Apps settings because no client secret exists locally.
