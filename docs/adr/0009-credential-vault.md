# ADR 0009 — Provider credentials live in a vault, checked before they are saved

- **Status:** Accepted (2026-11-17)
- **Context links:** spec §8.2 (auth flow, status check), §8.3 (auth failures), §11.2 (what must
  never be stored), §11.3 (search logs for a test secret); decision "bring your own account"

## Context

Enzo ships no models: each user connects their own provider accounts. Spec §11.2 says API keys and
tokens "live only in a secure vault or the provider's OAuth store, never in memory, files, logs,
or transcripts". Enzo runs on laptops (which have an OS keychain) and on servers or containers
(which usually do not).

## Decision

1. **Vault order:** `ENZO_VAULT_KEY` set → an encrypted file (`vault.json`); else the OS keychain
   through `keyring` (macOS Keychain, Windows Credential Locker, Secret Service); else **refuse**
   with a message that says how to create a key (`enzo-server --new-vault-key`).
2. **Never plaintext:** keychain backends that are fake (`fail`, `null`), plaintext
   (`keyrings.alt`) or low priority (< 1) are rejected. There is no plaintext fallback.
3. **Encrypted file format:** AES-256-GCM per entry (`cryptography`), a random 96-bit nonce per
   write, and the entry name as associated data, so an entry copied under another name fails to
   decrypt. A wrong key or a modified file raises `VaultCorruptError`; nothing is guessed.
4. **Files:** written atomically (temp file + `os.replace`), owner-only (0600) from creation,
   in a 0700 directory (`ENZO_CONFIG_DIR`, default `~/.config/enzo`).
5. **Index without secrets:** `connections.json` holds only provider, method and time, validated
   strictly when read, so the UI can list connections without touching the vault.
6. **Check before save:** a key is tried against the provider (list models: read-only, free,
   one attempt, no SDK retries) and saved only if accepted. `POST /connections/{p}/check`
   re-checks a saved key (spec §8.2 status check).
7. **Key wins over environment:** a connected account is used before `*_API_KEY` variables. A
   key change drops that provider's cached adapters at once (`Router.forget`).
8. **Nothing echoes a key:** connection responses never include it; the gateway's 422 handler
   drops the submitted value from every validation error (FastAPI echoes it by default).
9. **One writer at a time:** the encrypted file and the connections index are read, changed and
   rewritten under an exclusive file lock (`.<name>.lock` beside each, mode 0600), so two Enzo
   processes saving at once (the gateway and `enzo connect`) never drop each other's entry. A key
   that is not valid base64 of the right length stops with a plain error naming
   `ENZO_VAULT_KEY`/`vault.key`, not a traceback.
10. **No keychain on a desktop (amended 2026-12-18).** Linux and WSL often have no keychain, and
    connecting a model key failed with "set ENZO_VAULT_KEY". Now, when there is no
    `ENZO_VAULT_KEY`, no `vault.key` and no secure keychain, the gateway's start makes `vault.key`
    itself (0600 from the first byte, in a 0700 config folder) and logs one warning: the keys are
    encrypted with a file only the user can read, which is less safe than a keychain.
    - It never makes one over credentials it cannot open now: a `vault.json` with no key, or a
      non-empty `connections.json` whose secrets are in a keychain that is not running. That case
      keeps the old error and says why, because a new key would hide the old credentials.
    - Only the gateway makes it (`open_vault(..., make_key=True)`). `enzo doctor` and other
      readers never do; doctor reports "encrypted file, key in vault.key (less safe than a
      keychain)".
    - Two starts at once share one key: the second reads the file the first wrote.

## Consequences

- Laptops need no setup: the OS keychain is used.
- Servers and containers set `ENZO_VAULT_KEY`, or get `vault.key` made on first start (point 10). Whoever holds it can read the vault, so it is
  handled like any deployment secret. Losing it means reconnecting accounts, not data loss.
- A provider outage blocks connecting (the key cannot be checked) rather than saving an unchecked
  key. The error says so plainly ("could not check the key", HTTP 502), distinct from "rejected".
- OAuth logins (Sign in with ChatGPT) add a new credential type to the same vault later.
