# ADR 0057 — Telegram removed

- **Status:** Accepted (2026-12-05). Decision by Atishay: "take off Telegram", the whole feature.
- **Supersedes:** ADR 0046 (Telegram bot). Touches ADR 0048 (guided setup: one step fewer) and 0054 (updates: no
  bot to keep a gateway on).

## Context

Telegram (ADR 0046) let the user talk to Enzo through their own bot. It was never tested with a real bot, it added a
long-polling worker, two tables, an account type, a setup step, a `/telegram` command and a web panel, and its open
questions (held group replies across restarts) kept growing. Atishay chose to drop it.

## Decisions

1. **Everything goes:** `enzo.telegram`, the `/telegram` routes, the bridge worker, `/telegram` in the terminal, the
   web pairing panel, the setup step, the `enzo doctor` line and the launcher's "stays on for Telegram".
2. **Migration 0027 drops `telegram_bots` and `telegram_chats`.** Chats that talked through the bot stay as ordinary
   chats: they hold the user's own words.
3. **A saved bot token is deleted at the next start** (`build_accounts`): a secret for a feature that no longer exists
   must not linger in the vault. A broken account index never stops Enzo starting: the clean-up is skipped with a
   warning (`accounts.telegram_cleanup_failed`) and the index is left as it is. Always-on setup (`ensure_vault`) now
   reads the index's real shape (provider names at the top), so a Mac that keeps accounts in its keychain keeps using
   it instead of getting a new, empty vault file (that check never matched before).
4. **The runner's `stays_on` hook goes too:** only the bot used it.
5. Kept: the memory guard still refuses a Telegram-shaped bot token (any secret stays out of memory), and the `external`
   chat kind stays (spec §10.2).

## Not done

- No other messaging surface replaces it. Phone access is planned through Tailscale once the gateway has a token.
