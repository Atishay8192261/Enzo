# ADR 0093 — Login vault: sign-in forms filled from a passphrase-locked vault

- **Status:** Accepted (2026-12-17).
- **Spec:** §11.2 (secrets never in plaintext), §12.3 (approvals), §12.5 (private details sent out).
- **Builds on:** ADR 0027 (browser use), 0049 (Approve for this session), 0068 (backup), 0029 (discretion).
- **Decided by Atishay (2026-12-16):** unlock with a vault passphrase, always (never the keychain); use only to fill
  sign-in forms in Enzo's own browser, on the exact site the login was saved for, after the user approves each use.

## Context

Browser tasks stop at every sign-in: `browser_type` refuses nothing, but a password field asks first and the tool
description tells the brain never to ask for a password in chat, so the user signs in by hand in the browser window.
Password managers and agent products fill logins without the model seeing them.

What exists:

- `accounts/vault.py` keeps Enzo's own secrets (API keys, tokens) in the OS keychain or an AES-256-GCM file whose key is
  in the keychain or `vault.key`. It unlocks without the user: wrong for this vault, which the user decided must need a
  passphrase every time.
- `browser/session.py` and `browser/tools.py`: a ref-based browser (Playwright, `aria-ref=`), `prepare` steps that pin the
  element the user approves (`Session.pin`, `check_pin`), `rules.secret_kind` that says a field is a password, and
  `_hide_secrets` that keeps typed passwords out of what the brain reads back.
- `tools/registry.py`: a tool with no `session` rule and an `always_asks` reason asks every time; "Approve for this
  session" never covers it (ADR 0049).
- `cryptography` 50.0.2 is a dependency and has `Argon2id` and `AESGCM`.

## Decision

1. **A separate store, `logins.vault`,** in the private settings folder (0600 in 0700, `paths.private_dir`). JSON:
   `{"format": 1, "kdf": {...}, "check": {...}, "logins": [...]}`.
   - **Key:** Argon2id from the passphrase, salt 16 random bytes, `iterations=3`, `lanes=4`, `memory_cost=65536` KiB
     (64 MiB), 32-byte output (OWASP's first recommended set is 46 MiB/1 pass; this is stronger and still under a second).
     The parameters are stored in the file, so they can be raised later without breaking old vaults.
   - **Check value:** a fixed plaintext sealed with the key, so a wrong passphrase is told apart from a damaged file.
   - **Each login:** `id` (random), `site` (the origin: scheme, host and port, lowercased, as saved), `username` (plain:
     it shows on cards), and the password sealed with AES-256-GCM, a fresh 12-byte nonce, associated data
     `id\nsite\nusername`, so a sealed password cannot be moved to another site or name.
   - Writes go to a temporary file and replace the old one.
2. **Locked by default.** After a restart, after 15 minutes without use, and on "Lock now". The derived key lives only
   in the gateway's memory; the passphrase is never kept. Five wrong passphrases in a row lock unlocking for a minute.
3. **Setup and use from the apps, never by the brain:**
   - `GET /logins`: `{set_up, unlocked, logins: [{id, site, username}]}`. No password, ever.
   - `POST /logins/setup {passphrase}`: once, when no vault exists, at least 12 characters.
   - `POST /logins/unlock {passphrase}` and `POST /logins/lock`.
   - `POST /logins {site, username, password}` (unlocked only) and `DELETE /logins/{id}` (works locked too).
   - No reveal, no export, no change-passphrase in this version (a new vault replaces the old one: delete the file).
4. **The brain sees only a placeholder.** A new tool, `browser_sign_in(login, username_ref, password_ref)`:
   - It takes a login id from `browser_logins`, which lists only the logins saved for the page's own site
     (`{id, site, username}`), and the refs of the username and password fields on the page.
   - Its `prepare` step checks, before the card shows:
     - the vault is unlocked;
     - the login's site equals the page's origin exactly, with no subdomain or other port;
     - the password ref is a password field (`secret_kind == "password"`);
     - the username ref, when given, is a field.
     Each element is pinned as other steps are.
   - **The card:** "Sign in to <site> as <username>". It has no session rule and `always_asks`
     ("it signs in with a saved password"), so every use asks.
   - **On approval:** code decrypts the password, fills both fields with `locator.fill`, does not press Enter, and returns
     the page view. The password is never an argument, a result, a log field, a card word, an outbound record or part
     of the saved chat. `browser_type`'s own rules still apply to whatever the brain submits next.
5. **Never anywhere else.**
   - `logins.vault` is not in `CONFIG_PARTS`, so backups never hold it. Like accounts and sign-ins, logins are added
     again after a restore.
   - Exports, memory and recall never see a password: only the tool's placeholder words are saved.
   - The vault and the endpoints log ids and sites only.
6. **Clients.**
   - The web Settings gets a Logins panel: set up, unlock, lock, add, delete, and a list showing site and username.
   - The terminal gets `/logins`, `/logins unlock`, `/logins lock`, `/logins add <site> <username>` (the password is
     asked for with hidden input, never in the command line) and `/logins delete <n>`.
   - Passphrases and passwords are never kept in client state after they are sent.

7. **Sign-in method (reference-app gap 11).** A login has a `method`: `password` (the default, and every login saved before
   methods existed), `google`, `microsoft` or `email_code`.
   - Only a `password` login seals a password. The others keep site and username only; adding one with a password,
     or a `password` login without one, is refused (422).
   - `browser_logins` shows the method. `browser_sign_in` and `reveal` refuse any other method: there is nothing to
     fill, so the brain is told to use the site's own button, and that click asks the user as any agree-step does.
   - An unknown method in the file reads as a damaged vault.

## Consequences

- A sign-in needs the user twice: once to unlock (per gateway run or idle period) and once per use. That is the decision,
  not friction to remove.
- A phishing page on another origin can never receive a saved password: the origin check is code, not the brain's
  judgement. A page that is the real site but compromised still can: the same limit as any password manager.
- Losing the passphrase loses the logins: there is no recovery by design.
- Two-factor codes are not stored; the user types them in the browser window, as today.

## Addendum: sign in once without saving (reference-app gap 2)

When no saved login fits, `browser_ask_sign_in(password_ref, username_ref?, username_hint?)` asks the user on its card.

- `prepare` checks the page's origin and that the password ref is a hidden password field, and pins both fields and
  the site. The card says "Sign in to <site> with details you type once". It has `always_asks`, so every use asks.
- Pending cards for this tool carry `login: {site, username_hint}` in the SSE `approval_needed` event and in
  `pending_approvals`. The hint is the brain's guess, shown as plain words; the user may change it.
- The app answers with `POST /conversations/{id}/approvals/{aid}/login {username, password}`. The gateway holds the
  two in memory only, keyed by chat, site and pinned field, for at most 2 minutes, then approves the card. A plain
  `approved: true` on such a card is refused (409): it would give the step nothing to fill. Declining uses the usual
  route and holds nothing.
- On resume the step takes the details once, checks the pins and origin again, fills both fields with `locator.fill`
  and does not press Enter. The page it returns has the password and the username (4+ characters) taken out.
- Nothing is written to disk, the vault, the chat, logs or the brain's context. A restart or a 2-minute wait drops
  the details, and the step tells the brain to ask again.
- The terminal app answers such a card the same way: `y` opens a two-line prompt (the username, starting as the hint,
  then the password as dots only, held in a ref and handed over once on Enter). `Esc` sends nothing and leaves the
  card open; `n` declines. A bare `y` is never sent as a plain yes, and the app's own keys wait while it is open.
