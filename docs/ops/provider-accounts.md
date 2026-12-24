# Provider accounts: setup and operations

Enzo uses the user's own model accounts. This is the setup and operations document spec §8.2 asks
for. Design: ADR 0009.

## Supported today

| Provider | How to connect |
| --- | --- |
| Anthropic (Claude) | API key (Anthropic forbids third-party apps from using Claude.ai logins) |
| OpenAI (GPT) | **Sign in with ChatGPT** (your ChatGPT plan pays, no key), or an API key (ADR 0013) |
| xAI (Grok) | API key |
| Moonshot (Kimi) | API key |
| Gemini | API key, with billing on (ADR 0130) |

**Gemini: use a key with billing on.** Make one at <https://aistudio.google.com/apikey>. What a free key
sends may be read by people at Google and used to improve its products, and Google's terms say not to
send personal things that way. In the EEA, Switzerland and the UK, its terms allow only paid use in an
app. Google sells credit from $5. The strongest model, Gemini 4 Neon, takes no free key at all. Enzo
asks Google not to keep a log of any request (`store: false`).

## Service accounts (used by tools)

| Service | What connecting it does | Without it |
| --- | --- | --- |
| Tavily | Raises web search limits (1,000 free searches a month, no card) | Search still works, keyless and rate-limited |
| GitHub | Issues, pull requests, CI and releases on your repos (fine-grained token, setup in `docs/connectors/github.md`) | No GitHub tools |

Connect Tavily with `/login tavily` or **Continue with Tavily** in the web Accounts panel: you sign
in on Tavily's own page, with no key to copy (ADR 0114). The sign-in is kept in the vault. A pasted
key works too (`/login tavily key`): it is checked with Tavily's usage endpoint (no credits spent)
first. Signing out forgets the sign-in on this computer. Tavily keeps a key named
`mcp_auth_default` in your account, which every app signed in to Tavily shares: delete it there to
end them all.

## Setup

- **Laptop:** nothing to do. Keys go to the OS keychain.
- **Server or container (no keychain):** create a vault key once and keep it secret:

```bash
cd server && uv run enzo-server --new-vault-key
```

Set it as `ENZO_VAULT_KEY` in the server's environment (a secret manager, not a committed file).

## Sign in with ChatGPT

Use your ChatGPT plan instead of an API key. Nothing to set up first.

1. **Terminal:** `/login chatgpt`. **Web:** Accounts → **Continue with ChatGPT**.
2. A browser tab opens on OpenAI's sign-in page. If no tab opens, the app shows a local link
   (`http://127.0.0.1:8787/auth/chatgpt/…`) to open by hand.
3. Sign in, name the app (Enzo suggests "Enzo") and allow it to use your plan. The first time,
   OpenAI also asks which workspace it is for.
4. The tab says "Signed in to Enzo" and the app says which account is connected.

OpenAI's page may say "OpenAI has not verified this agent or its name." That is expected: Enzo is
an open-source app each person runs on their own computer, and OpenAI registers a client for it on
your first sign-in. Nothing is wrong with your account.

What to know:

- **Usage:** GPT replies count toward your plan. Review or limit Enzo's share at
  <https://chatgpt.com/settings/usage>. On Plus, the five-hour limit is shared with ChatGPT and
  other apps. Replies show "Using ChatGPT plan" instead of a price.
- **Models:** only models your plan includes can be picked. Others show as unavailable.
- **Staying signed in:** Enzo renews the hour-long access token by itself. If the sign-in ends (you
  disconnected Enzo in ChatGPT settings, or 30 days without use), Enzo says
  "Sign in again: /login chatgpt".
- **Another account:** `/login chatgpt new` registers a different ChatGPT account and replaces the
  current one. Signing in again normally reuses the account Enzo knows.
- **Sign out:** `/logout openai` (web: Sign out). Enzo asks OpenAI to end the session (retrying a
  network failure or server error, up to about 20 seconds), then forgets the tokens whatever OpenAI
  said. The app says which happened: "Signed out of ChatGPT (you@…). OpenAI ended the session.", or
  that OpenAI did not confirm it (could not be reached, or refused) with the link to disconnect Enzo
  in ChatGPT Settings → Usage. Signing out again says "Already signed out". The log has one
  `chatgpt sign-out` line with the outcome (never a token).
- **Where it works:** on the computer running Enzo. The browser comes back to the gateway on
  `127.0.0.1`, and `auth.openai.com` and `api.openai.com` must be reachable.
- **Switching to a key:** connecting an OpenAI API key replaces the ChatGPT sign-in (and ends its
  session), and the other way round.

## Connect from the apps

- **Terminal:** `/login <provider>` opens a hidden prompt: paste the key (only dots are drawn),
  Enter saves, Esc cancels. `/connections` lists providers, `/check <provider>` tests a saved key,
  `/logout <provider>` deletes it from this computer ("Its API key was deleted from this
  computer"; the key itself still exists at the provider: delete it there if you no longer need
  it). A key typed on the command line itself is refused.
- **Web:** open **Accounts**: one password field per provider, plus Check and Disconnect.

## Operations

| Task | API |
| --- | --- |
| List providers, models and connection state | `GET /connections` |
| Connect (key is checked with the provider first) | `PUT /connections/{provider}` `{"api_key": "…"}` |
| Start Sign in with ChatGPT | `POST /connections/openai/chatgpt` `{"new_account": false}` → `{"login_id", "url"}` |
| Follow a sign-in | `GET /connections/openai/chatgpt/{login_id}` → `{"status", "message", "first_time", "usage_url"}` |
| Health check a saved key or sign-in | `POST /connections/{provider}/check` → `{"ok": …, "detail": …}` |
| Disconnect (deletes the key, or signs out) | `DELETE /connections/{provider}` → `{"remote_sign_out": "confirmed" \| "not_confirmed" \| null}` |
| Rotate a key | connect again with the new key; the old one is replaced at once |

## Errors

| HTTP | Meaning | What to do |
| --- | --- | --- |
| 422 "rejected this key" | The provider refused the key | Create a new key, connect again |
| 502 "could not check the key" | Provider unreachable, rate limited or down | Retry later; nothing was saved |
| 409 "not connected" | No key saved for this provider | `/login <provider>` |
| 503 | No keychain, no `ENZO_VAULT_KEY`, and credentials saved before that Enzo cannot open (a `vault.json` with no key, or a keychain that is not running) | Set `ENZO_VAULT_KEY` to the old key, or start the keychain. With nothing saved yet, Enzo makes `config/vault.key` itself (less safe than a keychain) |

ChatGPT sign-in messages:

| Message | Meaning | What to do |
| --- | --- | --- |
| "…was not allowed to use your ChatGPT plan" | Plan use was declined on the consent screen | `/login chatgpt` again and allow it, or use an API key |
| "That is a different ChatGPT account…" | The browser signed in as someone else | Sign in as the same account, or `/login chatgpt new` |
| "Your ChatGPT plan's usage limit for Enzo is reached" | Plan or app limit hit | Review it at chatgpt.com/settings/usage |
| "This ChatGPT account or workspace can't use its plan in Enzo" | Not eligible (plan, workspace policy) | Use an API key: `/login openai` |
| "Your ChatGPT sign-in has ended" | The renewal was refused | `/login chatgpt` |
| 500 "cannot decrypt vault entry" | Wrong `ENZO_VAULT_KEY` or a modified `vault.json` | Restore the right key, or delete `vault.json` and reconnect |

## Keys from environment variables (developers only)

Enzo ignores provider keys exported in the shell (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, …) unless
the gateway runs with `ENZO_USE_ENV_KEYS=1`. Otherwise a key in your shell would be used, and
billed, while the app says "not connected" (issue #24). When opted in, those providers show as
connected with method `environment`; a connected account still takes precedence, and the app
cannot disconnect an environment key (unset the variable instead).

## Where things live

- Keys: the OS keychain (service `enzo`), or `$ENZO_CONFIG_DIR/vault.json` encrypted (0600).
- `$ENZO_CONFIG_DIR/connections.json`: provider, method and time only. No secrets.
- Never in the database, transcripts, logs, or API responses.
