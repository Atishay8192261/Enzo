# ADR 0046 — Telegram: the user's own bot, long-polled from their own machine

- **Status:** Superseded by ADR 0057 (2026-12-05: Telegram removed). Accepted 2026-12-01. Decision by Atishay (2026-11-30): add a messaging surface, Telegram.
- **Spec:** §10.1–10.2 (more than one surface, same memory and goals; external chats), §12.2–12.5
  (authority, approvals, discretion), §11.2/§11.3 (secrets only in the vault), §9.2–9.4 (reminders and
  reports reach the user). Builds on ADR 0009 (vault), 0014 (approval ids), 0029 (outbound check),
  0033 (images), 0034 (always on), 0038 (files go with the reply).

## Decision

1. **Bring your own bot, no server.** The user makes a bot with @BotFather and pastes its token with
   `/login telegram` (or the web Accounts panel): the existing hidden-key flow, checked with `getMe`,
   kept only in the vault. Enzo reads the bot with `getUpdates` long polling (50 s) from the user's own
   machine: no webhook, no public address, nothing Enzo runs. `deleteWebhook` first (the two exclude
   each other). `enzo deploy` makes it 24/7 (ADR 0034).
2. **Thin hand-built client** (`enzo.telegram.api`, Bot API 10.5 read 2026-11-30) on the shared httpx
   client: about a dozen methods. The token is in every URL, so errors carry only the method, Telegram's
   code and description; never a URL or an httpx message. `KEY_SHAPES` knows the token's shape, so memory
   refuses it and `redact` removes it. `ENZO_TELEGRAM_API` points at a test server (https, or loopback
   http only).
3. **Pairing: one owner.** Before pairing, a private message to the bot gets a one-time 6-digit code
   (10 minutes; at most 5 waiting; one per asker); the owner types `/telegram pair <code>` in Enzo's
   terminal or web, which only they can reach, so a stranger cannot pair by guessing over Telegram. Five
   wrong codes void every waiting one. Pairing stores the owner's user id and private chat id (and the
   app's time zone, which Telegram does not give). After pairing every other sender is ignored, silently,
   and logged by user id only. `/logout telegram` deletes the token and unpairs every bot;
   `/telegram unpair` unpairs only.
4. **Chatting.** The owner's private messages are turns (origin `user`, device `telegram`) in one Enzo
   chat "Telegram" (kind `side`): same memory, goals and people. `/new`, `/stop` (and Telegram's own stop
   button on a draft) and `/help` are bot commands. Replies stream with `sendMessageDraft` (the Bot API's
   streaming draft, once a second, `can_stop`), then arrive as one message: Markdown turned into
   Telegram's HTML by escaping everything first and only then making tags (b, i, s, code, pre, a with
   http/https/mailto/tg links, blockquote); a reply over 4096 characters is cut between lines, code blocks
   fenced again; a piece Telegram refuses goes as plain text. Drafts replace the brief's "send then edit":
   the notification then carries the whole reply, and no half message stays in the chat. If drafts fail,
   typing dots are shown instead. Photos (and image files) go in as image parts (ADR 0033); other files
   are said to be unread. Files a reply makes go out as documents (ADR 0038).
5. **Approvals by button.** A card in the owner's private chat: what Enzo wants to do in plain words,
   the privacy lines, the detail, and the exact arguments (expandable), never a tool name. Buttons carry
   `a:y|n:<approval id>:<chat key>` (64 bytes max). Only the owner, pressing on a card in the owner's own
   chat, decides; the chat must be one Telegram manages; `Store.decide` makes a decision final and binds
   it to that chat and id (ADR 0014). When nothing is left undecided the turn resumes and streams back.
   The same card shows in the terminal and web when the Telegram chat is opened there; whichever answers
   first wins, the other is told "already decided".
6. **Groups.** The bot answers only the owner, only when addressed (@name or a reply to the bot). Each
   group is its own chat (kind `external`, so its text is not indexed for recall). The turn carries a note:
   others read the reply, reveal nothing from memory unless asked. Everything it would post passes the
   outbound check with a new channel `group` (every kind counts, contact details too). A reply holding a
   private detail is held and the owner is asked in private ("Post it" / "Don't post"): that tap is the
   explicit ask. Approval cards and files of a group turn go to the private chat only.
7. **Reports while away.** `Reach` fans reminders, scheduled-task reports, watch, helper and workflow
   notices out to the desktop and, when paired and `deliver` is on (default; `/telegram deliver off`),
   to the owner's chat. A paired bot is a runner worker whose `busy()` keeps a gateway left on in the
   background ("Enzo stays on in the background for your Telegram chat").
8. **Exactly once.** `telegram_bots.update_offset` moves past an update in one `UPDATE … WHERE offset <=
   id` before it is handled (migration 0020): an update is never handled twice, across restarts or two
   gateways on one database. A crash between claim and turn loses that one message (never repeats it).
9. **Resilience.** Network drops back off 1 → 60 s; a 429 waits its `retry_after`; sends are spaced one a
   second per chat (three in groups: 20 a minute) and retried; 401/404 on getMe/getUpdates stops reading
   with "Telegram rejected the bot token. Connect it again: /login telegram"; 409 says another program
   reads this bot. `GET /telegram` and `enzo doctor` show it.

## Limits (honest)

- The real Bot API was not reached from the cloud session with a real bot (no token); everything ran
  against a fake Bot API with the documented shapes. First real-bot run is on the laptop.
- Words, not meaning (ADR 0029): a private detail paraphrased in a group reply is not caught; the group
  note asks the model not to.
- Only images are read from incoming files; voice notes, other documents, edited messages and channels
  are ignored.
- A decision in the app resumes the turn there: the reply then shows in the app, not in Telegram.
